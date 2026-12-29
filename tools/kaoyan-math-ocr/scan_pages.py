"""Render selected PDF books in batches and emit page-aligned Markdown for DeepTutor."""
from pathlib import Path
import subprocess
import sys
import tempfile

import pymupdf

from ocr_scanned_books import normalize_page

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
from import_books import indexed_materials, page_rotation

OCR = ROOT / 'tools' / 'winocr_pages.ps1'
TITLES = (
    '机械设计课程设计指导书（第二版）', '机械设计课程设计图册（第三版）',
    '机械零件手册（第五版）', '机械设计（第十一版·第一至四篇）',
    '高等数学竞赛题解析教程（2018）', '高等数学精题精讲精练（2014）',
)


def scan(mid, doc, start, end, work):
    with tempfile.TemporaryDirectory(dir=work) as folder:
        batch = Path(folder)
        for i in range(start, end):
            page = doc[i]
            scale = 1850 / max(page.rect.height, page.rect.width)
            matrix = pymupdf.Matrix(scale, scale).prerotate(page_rotation(mid, i + 1))
            page.get_pixmap(matrix=matrix).save(
                batch / f'{i+1}.jpg', jpg_quality=92
            )
        subprocess.run(
            ['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy',
             'Bypass', '-File', str(OCR), '-InputDir', folder],
            stdout=subprocess.DEVNULL, check=True, timeout=600,
        )
        for i in range(start, end):
            text = normalize_page((batch / f'{i+1}.txt').read_text('utf8'))
            yield text or '（图版或空白页，见原书）'


def main():
    work = ROOT / 'tmp' / 'pdfs'
    work.mkdir(parents=True, exist_ok=True)
    ids = indexed_materials()
    for title in TITLES:
        if title not in ids:
            continue
        mid = ids[title]
        original, = (ROOT / 'data/user/workspace/reading' / mid / 'raw').glob('*.pdf')
        with pymupdf.open(original) as doc:
            result = work / f'{title}（OCR文字版）.md'
            copies = (ROOT / 'data/knowledge_bases').glob('*/raw/' + result.name)
            if any(p.is_file() and p.read_text('utf8').count('<!-- page ') == len(doc)
                   for p in [result, *copies]):
                continue
            pages = []
            for start in range(0, len(doc), 90):
                pages.extend(scan(mid, doc, start, min(start+90, len(doc)), work))
                print(title, len(pages), '/', len(doc), flush=True)
            if len(pages) != len(doc) or sum(map(len, pages)) < 40 * len(doc):
                raise ValueError(f'Check extraction of {original.name}')
            contents = [f'# {title}']
            for page, text in enumerate(pages, 1):
                contents.append(f'<!-- page {page} -->\n{text}')
            result.write_text('\n\n'.join(contents), encoding='utf8')


if __name__ == '__main__':
    main()
