"""Extract text-bearing slides and embedded drawing assets from legacy .ppt files.

The .ppt binary format is an OLE compound document whose "PowerPoint Document"
stream holds MS-PPT records. A container record has a record header
(verAndInstance, recType, recLen); a record with ver == 0xF is a container and
its payload is another record sequence.

This tool locates the persist directory, reads the slide persist list in
presentation order, and walks each SlideContainer for text atoms:
TextCharsAtom (UTF-16LE) and TextBytesAtom (legacy single-byte, decoded here
as GBK). CString atoms are dropped: they carry control strings and embedded
hyperlink targets rather than slide body text.

Usage:
    python ppt_legacy_text_extract.py <input.ppt> <output.md>
    python ppt_legacy_text_extract.py <input.ppt> <output.md> --media-dir <dir>

Requires olefile (available in the DeepTutor .venv). Slides whose content is
only images/formulas yield empty bodies; this is expected, not an error.
"""

import sys
import struct
import io
import os
import re
import html
import zipfile
from pathlib import Path

import olefile

TEXT_CHARS = 0x0FA0
TEXT_BYTES = 0x0FA8
EMBEDDED_DRAWING = 0xF122
REC_DOCUMENT = 0x03E8
REC_SLIDE_LIST_WITH_TEXT = 0x0FF0
REC_SLIDE_PERSIST = 0x03F3
REC_SLIDE_CONTAINER = 0x03EE
REC_PERSIST_DIRECTORY = 0x1772


def records(buf: bytes, start: int, end: int):
    off = start
    while off + 8 <= end:
        ver_inst, rec_type, rec_len = struct.unpack_from("<HHI", buf, off)
        ver = ver_inst & 0xF
        instance = ver_inst >> 4
        if rec_len < 0 or off + 8 + rec_len > end:
            return
        yield off, ver, instance, rec_type, rec_len
        off += 8 + rec_len


def read_persist_directory(buf: bytes, stream_end: int) -> dict:
    persist = {}
    for off, ver, inst, rec_type, rec_len in records(buf, 0, stream_end):
        if rec_type != REC_PERSIST_DIRECTORY:
            continue
        pay = buf[off + 8 : off + 8 + rec_len]
        i = 0
        while i + 4 <= len(pay):
            first = struct.unpack_from("<I", pay, i)[0]
            i += 4
            persist_id = first & 0xFFFFF
            count = first >> 20
            for j in range(count):
                persist[persist_id + j] = struct.unpack_from("<I", pay, i)[0]
                i += 4
    return persist


def collect_text(buf: bytes, start: int, end: int) -> list:
    texts = []
    for off, ver, inst, rec_type, rec_len in records(buf, start, end):
        if ver == 0xF:
            texts.extend(collect_text(buf, off + 8, off + 8 + rec_len))
        elif rec_type == TEXT_CHARS:
            texts.append(buf[off + 8 : off + 8 + rec_len].decode("utf-16le", "replace"))
        elif rec_type == TEXT_BYTES:
            texts.append(buf[off + 8 : off + 8 + rec_len].decode("gbk", "replace"))
    return texts


def clean(text: str) -> str:
    text = text.replace("\r", "\n").replace("\x0b", "\n").replace("\x00", "")
    lines = [ln.strip() for ln in text.split("\n")]
    lines = [ln for ln in lines if ln and ln != "*"]
    return "\n".join(lines)


def find_records(buf: bytes, start: int, end: int, rec_type: int, out: list) -> None:
    """Recursively collect records of a given type from a container payload."""
    for off, ver, inst, rt, rl in records(buf, start, end):
        if rt == rec_type and ver != 0xF and rl > 8:
            out.append((off, rl))
        if ver == 0xF:
            find_records(buf, off + 8, off + 8 + rl, rec_type, out)


def extract_embedded_drawing(buf: bytes, record: tuple) -> dict:
    """Parse a DRS (DrawingML) drawing package from an embedded F122 record.

    Returns text runs and media files found inside the package. Most old
    courseware stores formulas as images here, so media is the valuable part.
    """
    off, rl = record
    payload = buf[off + 8 : off + 8 + rl]
    zip_pos = payload.find(b"PK\x03\x04")
    result = {"texts": [], "media": []}
    if zip_pos < 0:
        return result
    try:
        archive = zipfile.ZipFile(io.BytesIO(payload[zip_pos:]))
    except Exception:
        return result
    for info in archive.infolist():
        name = info.filename
        if name.endswith(".xml"):
            try:
                xml = archive.read(name).decode("utf-8", "replace")
            except Exception:
                continue
            for text in re.findall(r"<a:t(?:\s[^>]*)?>(.*?)</a:t>", xml, flags=re.S):
                cleaned = html.unescape(text).strip()
                if cleaned:
                    result["texts"].append(cleaned)
        elif name.startswith("drs/media/"):
            data = archive.read(name)
            result["media"].append((name, data))
    return result


def extract(path: Path, media_dir: Path | None = None) -> tuple[str, int, int]:
    ole = olefile.OleFileIO(str(path))
    buf = ole.openstream("PowerPoint Document").read()
    stream_end = len(buf)
    persist = read_persist_directory(buf, stream_end)

    doc_records = [r for r in records(buf, 0, stream_end) if r[3] == REC_DOCUMENT]
    if not doc_records:
        raise RuntimeError("no DocumentContainer found")
    off, _, _, _, rec_len = doc_records[0]
    slide_list_records = [
        r for r in records(buf, off + 8, off + 8 + rec_len)
        if r[3] == REC_SLIDE_LIST_WITH_TEXT and r[2] == 0
    ]
    if not slide_list_records:
        raise RuntimeError("no slide list found")
    sl_off, _, _, _, sl_len = slide_list_records[0]
    persist_atoms = [
        r for r in records(buf, sl_off + 8, sl_off + 8 + sl_len)
        if r[3] == REC_SLIDE_PERSIST
    ]
    pids = [struct.unpack_from("<I", buf, r[0] + 8)[0] for r in persist_atoms]

    parts = [
        f"# {path.stem}（原课件文字提取）",
        "",
        "> 由 `ppt_legacy_text_extract.py` 按 MS-PPT 二进制记录解析 `.ppt` 的 `PowerPoint Document` 流，按放映顺序输出每页文字，并提取每页嵌入的 DrawingML 绘图包（F122 记录）中的文字与内嵌媒体（可用 `--media-dir` 保存）。纯图片公式不会被 OCR。",
        "",
    ]
    with_text = 0
    for i, pid in enumerate(pids, 1):
        slide_off = persist.get(pid)
        if slide_off is None:
            parts += [f"## 第 {i} 页", "", "（该页持久化记录缺失，无法还原）", ""]
            continue
        _, rec_type, rec_len = struct.unpack_from("<HHI", buf, slide_off)
        if rec_type != REC_SLIDE_CONTAINER:
            parts += [f"## 第 {i} 页", "", "（该页记录类型异常，未抽取）", ""]
            continue
        slide_records: list = []
        find_records(buf, slide_off + 8, slide_off + 8 + rec_len, EMBEDDED_DRAWING, slide_records)
        embed_texts: list = []
        embed_media: list = []
        for rec in slide_records:
            parsed = extract_embedded_drawing(buf, rec)
            embed_texts.extend(parsed["texts"])
            embed_media.extend(parsed["media"])
        media_refs = []
        if media_dir is not None and embed_media:
            media_dir.mkdir(parents=True, exist_ok=True)
            for idx, (name, data) in enumerate(embed_media, 1):
                safe_name = name.replace("/", "_")
                dest = media_dir / f"slide{i:02d}_{idx:02d}_{safe_name}"
                dest.write_bytes(data)
                media_refs.append(dest.name)
        body = clean("\n".join(collect_text(buf, slide_off + 8, slide_off + 8 + rec_len)))
        parts.append(f"## 第 {i} 页")
        parts.append("")
        if embed_texts:
            parts += ["【嵌入绘图包文字】", ""] + [f"- {t}" for t in embed_texts] + [""]
        if media_refs:
            parts += [f"【本页内嵌媒体 {len(media_refs)} 个】", ""] + [f"- {m}" for m in media_refs] + [""]
        if body:
            parts.append(body)
            with_text += 1
        else:
            parts.append("（文本原子未识别到文字；若上方有嵌入绘图包文字或内嵌媒体，公式/插图内容即在此）")
        parts.append("")
    ole.close()
    return "\n".join(parts), len(pids), with_text


def main():
    media_dir: Path | None = None
    if "--media-dir" in sys.argv:
        pos = sys.argv.index("--media-dir")
        media_dir = Path(sys.argv[pos + 1])
        sys.argv = sys.argv[:pos] + sys.argv[pos + 2:]
    if len(sys.argv) != 3:
        print("usage: python ppt_legacy_text_extract.py <input.ppt> <output.md> [--media-dir <dir>]")
        raise SystemExit(2)
    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    text, total, with_text = extract(src, media_dir)
    dst.write_text(text, encoding="utf-8")
    print(f"slides={total} with_text={with_text} chars={len(text)} media={media_dir if media_dir else 'none'} -> {dst}")


if __name__ == "__main__":
    main()
