"""Publish the local course PDFs and page-aligned OCR files as native DeepTutor books."""
import argparse
import csv
from dataclasses import replace
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re

import pymupdf
from deeptutor.book.kb_health import digest_documents, fingerprint_kb_documents
from deeptutor.book.models import (
    Block, Book, BookInputs, BookSourceSummary, Chapter, Page, Progress, SourceAnchor, Spine,
)
from deeptutor.book.storage import BookStorage
from deeptutor.reading.catalog_store import ReadingCatalogStore
from deeptutor.reading.models import OutlineEntry, UnitReference
from deeptutor.reading.store import ReadingStore
from deeptutor.services.file_io import atomic_write_json, atomic_write_text

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / 'data/knowledge_bases'
SOURCES = ROOT / 'data/source_materials'
READING = ReadingStore()
CATALOG = ReadingCatalogStore()
BOOKS = BookStorage()
COURSES = {'kaoyan-math': '考研数学一', 'mechanical-design': '机械设计', 'math-competition': '大学生数学竞赛'}
TITLES = {
    '机械设计_第十一版': '机械设计（第十一版·第一至四篇）',
    '机械设计课程设计图册': '机械设计课程设计图册（第三版）',
    '机械设计课程设计指导书': '机械设计课程设计指导书（第二版）',
    '机械零件手册': '机械零件手册（第五版）',
    '大学生(本科': '高等数学精题精讲精练（2014）',
    '高等数学竞赛题解析教程': '高等数学竞赛题解析教程（2018）',
    '《机械设计》课程设计讲义': '《机械设计》课程设计讲义（2019 修改）',
    '历届真题': '全国大学生数学竞赛历届真题',
    '27考研数学武忠祥《高数基础篇-': '武忠祥高数基础篇·严选题（2027）',
    '27考研数学武忠祥《高数基础篇》': '武忠祥高数基础篇（2027）',
    '2028考研数学--': '武忠祥高等数学基础篇（2028）',
}


def short_name(stem):
    for prefix, title in TITLES.items():
        if stem.startswith(prefix):
            return title
    exam = re.search(r'（数学([一二三])）', stem)
    if exam:
        scope = '数学' + exam[1]
        if '1987-2008' in stem:
            return scope + '·真题真刷基础篇' + stem[-8:-5] + '（1987–2008）'
        subject = stem.split('2025')[1].split('分册')[0]
        return scope + '·真题真刷提高篇·' + subject + '（2009–2025）'
    return stem


def ocr_pages(path):
    parts = re.split(r'<!-- page (\d+) -->', path.read_text('utf8'))
    pages = [t.strip() for t in parts[2::2]]
    if not pages or list(map(int, parts[1::2])) != list(range(1, len(pages)+1)):
        raise ValueError(f'Invalid page sequence: {path.name}')
    return pages


def raw_document(kb, stem):
    names = [stem, short_name(stem), stem.replace(' （2019修改）', '_2019修改')]
    for name in names:
        for suffix in ['（OCR文字版）.md', '（逐页文字版）.md', '.md', '.pdf']:
            path = KB / kb / 'raw' / (name + suffix)
            if path.is_file():
                return path
    raise FileNotFoundError(stem)


@lru_cache(maxsize=1)
def indexed_materials():
    index = ROOT / 'data/资料索引.csv'
    if not index.exists():
        return {}
    with index.open(encoding='utf-8-sig', newline='') as stream:
        return {row['书名']: row['SHA256'][:16] for row in csv.DictReader(stream)
                if row['书名'] and row['书籍网址']}


def page_references(mid, texts):
    ids = indexed_materials()
    for i in range(1, len(texts) + 1):
        title = f'PDF 第 {i} 页'
        if mid == ids.get('武忠祥高数基础篇（2027）') and 21 <= i <= 232:
            title += f' · 正文第 {i-20} 页'
        elif mid == ids.get('机械设计课程设计图册（第三版）') and 7 <= i <= 107:
            title += f' · 图 {i-6}'
        elif mid == ids.get('机械设计课程设计指导书（第二版）') and 80 <= i <= 82:
            title += f' · 正文第 {i-5} 页 · 图 {i+41}'
        yield UnitReference(locator=i, source_href=f'#page={i}', title=title)


def store_text(mid, title, texts, outline, source):
    # Preserve captions, image references and raw bytes. Publish the manifest last.
    folder = READING.root / mid
    m = READING.manifest(mid)
    if len(texts) != m.unit_count:
        raise ValueError(f'Page mismatch: {m.filename}')
    if READING.annotations(mid):
        raise ValueError(f'Manual alignment needed: {m.filename}')
    ocr = source.name.endswith('（OCR文字版）.md') or mid == indexed_materials().get('全国大学生数学竞赛历届真题')
    changed = False
    if ocr:
        for i, text in enumerate(texts, 1):
            path = folder / 'units' / f'{i:04d}.txt'
            previous = path.read_text('utf8')
            markers = re.findall(r'\[图片 \d+: [^\]\n]+\]', previous)
            value = '\n'.join([text, *markers])
            if previous != value:
                atomic_write_text(path, value)
                changed = True
            texts[i-1] = value
    refs = page_references(mid, texts)
    atomic_write_text(folder/'unit_refs.json', json.dumps([r.to_dict() for r in refs], ensure_ascii=False))
    if not READING.outline(mid):
        atomic_write_text(folder/'outline.json', json.dumps([o.to_dict() for o in outline], ensure_ascii=False))
    updated = replace(m, title=title, char_count=sum(map(len, texts)),
                      extractor='windows-ocr+pdf' if ocr else m.extractor,
                      revision=m.revision + int(changed))
    atomic_write_json(folder/'manifest.json', updated.to_dict())
    CATALOG.register_manifest(updated)


def page_groups(mid, total):
    headings = {}
    if READING.exists(mid):
        for item in READING.outline(mid):
            label = ' '.join(item.title.split())
            if 1 <= item.locator <= total and not label.isdigit() and not label.startswith('组合 '):
                if item.level <= 2:
                    headings.setdefault(item.locator, label)
    if len(headings) < 2:
        headings = {i: f'第 {i}–{min(i+19, total)} 页' for i in range(1, total+1, 20)}
    headings.setdefault(1, '卷首')
    return [OutlineEntry(locator=i, title=headings[i]) for i in sorted(headings)]


@lru_cache
def fingerprints(kb):
    result = fingerprint_kb_documents(kb)
    if not result:
        raise ValueError(f'No fingerprints for {kb}')
    return result


def page_rotation(mid, number):
    ids = indexed_materials()
    if mid == ids.get('机械设计课程设计图册（第三版）') and number <= 108:
        return -90
    if mid == ids.get('机械设计课程设计指导书（第二版）') and 80 <= number <= 82:
        return 90
    return 0


def image_names(mid):
    folder = READING.root / mid / 'assets'
    folder.mkdir(exist_ok=True)
    with pymupdf.open(READING.raw_path(mid)) as doc:
        for page in doc:
            scale = 1700 / max(page.rect.width, page.rect.height)
            matrix = pymupdf.Matrix(scale, scale).prerotate(page_rotation(mid, page.number + 1))
            pix = page.get_pixmap(matrix=matrix, alpha=False)
            data = pix.tobytes('jpg', jpg_quality=85)
            name = hashlib.sha256(data).hexdigest()[:20] + '.jpg'
            dest = folder / name
            if not dest.exists():
                tmp = dest.with_suffix('.part')
                tmp.write_bytes(data)
                tmp.rename(dest)
            yield name


def publish(kb, mid, title, source, outline, texts, images):
    book_id = 'bk_' + mid
    if BOOKS.load_book(book_id):
        return
    base = f'/api/reading/materials/{mid}'
    label = 'PDF 原书' if images else 'OCR 文字版'
    count = len(texts)
    if images and (len(images) != count or any(not (READING.root/mid/'assets'/name).is_file() for name in images)):
        raise ValueError(f'Missing rendered pages: {mid}')
    docs = fingerprints(kb)
    if source.name not in docs:
        raise ValueError(source.name)
    anchor = SourceAnchor(kind='kb', kb_name=kb, ref=source.name)
    spine = Spine(book_id=book_id)
    sections = {o.locator: o.title for o in outline}
    for i, text in enumerate(texts, 1):
        if i in sections:
            chapter = Chapter(id=f'ch_{i:04d}', order=len(spine.chapters), title=sections[i],
                              source_anchors=[anchor])
            spine.chapters.append(chapter)
        page_id = f'pg_{i:04d}'
        chapter.page_ids.append(page_id)
        if images:
            body = (f'[打开原版 PDF 第 {i} 页]({base}/raw#page={i})\n\n'
                    f'![{title} 第 {i} 页]({base}/assets/{images[i-1]})')
        else:
            # OCR is literal text, not Markdown directives or LaTeX.
            body = re.sub(r'([\\*_$\x60\[\]<>#|~])', r'\\\1', text).replace('\n', '  \n')
        info = {'material_id': mid, 'locator': i, 'source_format': label}
        block = Block(id=f'blk_{i:04d}', type='text', status='ready', metadata=info,
                      source_anchors=[anchor], payload={'body': body, 'format': 'markdown'})
        page = Page(id=page_id, title=f'第 {i} 页', book_id=book_id, chapter_id=chapter.id,
                    status='ready', order=i-1, blocks=[block])
        BOOKS.save_page(page)
    refs = [BookSourceSummary(kind='manual', label=label, source_id=mid)]
    book = Book(id=book_id, title=title, status='ready', language='zh', knowledge_bases=[kb],
                sources=refs, page_count=count, chapter_count=len(spine.chapters),
                description=f'{COURSES[kb]} · {label}', kb_fingerprints={kb: digest_documents(docs)},
                kb_document_fingerprints={kb: docs}, metadata={'material_id': mid, 'source': source.name})
    inputs = BookInputs(language='zh', knowledge_bases=[kb], user_intent=title,
                        source_refs=[{'kind': 'manual', 'ref': mid, 'label': label}])
    BOOKS.save_inputs(book_id, inputs)
    BOOKS.save_spine(spine)
    BOOKS.save_progress(Progress(book_id=book_id))
    BOOKS.save_book(book)
    print(kb, book.id, title, count, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--course', choices=COURSES)
    parser.add_argument('--material')
    args = parser.parse_args()
    if READING.root.resolve() != ROOT/'data/user/workspace/reading':
        raise RuntimeError('Check DEEPTUTOR_HOME')
    for kb in COURSES:
        if args.course and kb != args.course:
            continue
        originals = {p.name: p for p in (SOURCES/kb).rglob('*.pdf')}
        for manifest in READING.list_materials():
            mid = manifest.material_id
            if manifest.filename not in originals or (args.material and mid != args.material):
                continue
            if BOOKS.load_book('bk_' + mid):
                continue
            pdf = originals[manifest.filename]
            with pdf.open('rb') as f:
                digest = hashlib.file_digest(f, 'sha256').hexdigest()
            with READING.raw_path(mid).open('rb') as f:
                if digest[:16] != mid or digest != hashlib.file_digest(f, 'sha256').hexdigest():
                    raise ValueError(pdf.name)
            source = raw_document(kb, pdf.stem)
            if source.name.endswith('（OCR文字版）.md'):
                texts = ocr_pages(source)
            elif mid == indexed_materials().get('全国大学生数学竞赛历届真题'):
                texts = [t.strip() for t in re.split(r'(?m)^## 第 [0-9]+ 页$', source.read_text('utf8'))[1:]]
            else:
                texts = [p.read_text('utf8') for p in sorted((READING.root/mid/'units').glob('*.txt'))]
            title = short_name(pdf.stem)
            outline = page_groups(mid, len(texts))
            store_text(mid, title, texts, outline, source)
            images = list(image_names(mid))
            publish(kb, mid, title, source, outline, texts, images)
        for source in (KB/kb/'raw').glob('*（OCR文字版）.md'):
            stem = source.name.removesuffix('（OCR文字版）.md')
            if kb != 'kaoyan-math' or stem+'.pdf' in originals:
                continue
            mid = hashlib.sha256(source.read_bytes()).hexdigest()[:16]
            if args.material and mid != args.material:
                continue
            title = short_name(stem)+' · OCR 文字版'
            texts = ocr_pages(source)
            outline = page_groups(mid, len(texts))
            if not READING.exists(mid):
                READING.ingest_units(mid, filename=source.name, units=texts, unit='page',
                                     title=title, outline=outline, extractor='windows-ocr')
            CATALOG.register_manifest(READING.manifest(mid))
            publish(kb, mid, title, source, outline, texts, [])


if __name__ == '__main__':
    main()
