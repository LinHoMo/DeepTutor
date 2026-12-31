"""Read-only verification of study indexes, PDF pages and serving routes."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import re
import sqlite3

import httpx
import pymupdf

DATA = Path(__file__).resolve().parents[1] / 'data'
WORKSPACE = DATA / 'user/workspace'


def require(ok, item):
    if not ok:
        raise ValueError(item)


def read_index(name, column, subjects, hashes):
    with (DATA / name).open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.DictReader(stream))
    for row in rows:
        path = DATA / row[column]
        require(path.is_file() and path.resolve().is_relative_to(DATA), row[column])
        require(subjects.get(row['知识库']) == row['学科'], f'Wrong subject in {name}: {row[column]}')
        if hashes:
            with path.open('rb') as source:
                require(hashlib.file_digest(source, 'sha256').hexdigest() == row['SHA256'], path)
    return rows


def check_pdf(book, root, client):
    mid = book['metadata']['material_id']
    folder = WORKSPACE / 'reading' / mid
    raw, = (folder / 'raw').glob('*.pdf')
    with pymupdf.open(raw) as original:
        total = original.page_count
    require(total == book['page_count'], raw)
    require(len(list((folder / 'units').glob('*.txt'))) == total, folder)
    path = f'/api/reading/materials/{mid}/raw'
    with raw.open('rb') as stream:
        for offset in (0, raw.stat().st_size // 2, raw.stat().st_size - 64):
            response = client.get(path, headers={'Range': f'bytes={offset}-{offset+63}'})
            stream.seek(offset)
            require(response.status_code == 206 and response.content == stream.read(64), (path, offset))
            require(response.headers.get('content-type') == 'application/pdf', path)
    for index in range(1, total + 1):
        page = root / 'pages' / f'pg_{index:04d}.json'
        blocks = json.loads(page.read_bytes())['blocks']
        originals = [block for block in blocks if block['metadata'].get('material_id') == mid]
        require(len(originals) == 1, page)
        block = originals[0]
        body = block['payload']['body']
        require(block['status'] == 'ready' and block['metadata']['locator'] == index, page)
        require(f']({path}#page={index})' in body, page)
        asset = re.search(r'/assets/([0-9a-f]{20}[.]jpg)[)]', body)
        require(asset and (folder / 'assets' / asset[1]).is_file(), page)
    return total


def check(client, hashes):
    catalog = json.loads((DATA / 'knowledge_bases/kb_config.json').read_bytes())['knowledge_bases']
    subjects = {key: value['description'].split('｜', 1)[0] for key, value in catalog.items()
                if value.get('type') != 'subagent' and (DATA / 'knowledge_bases' / key / 'raw').is_dir()}
    sources = read_index('资料索引.csv', '原件路径', subjects, hashes)
    documents = read_index('入库索引.csv', '入库资料路径', subjects, hashes)
    paths = {p.relative_to(DATA).as_posix() for key in subjects
             for p in (DATA / 'knowledge_bases' / key / 'raw').rglob('*') if p.is_file()}
    require(paths == {row['入库资料路径'] for row in documents}, 'Knowledge library index differs')
    books = client.get('/api/books').raise_for_status().json()['books']
    online = {b['id']: b for b in books if b.get('metadata', {}).get('material_id') and b['source'] == 'own'}
    indexed = {row['书籍网址'].split('/')[-1]: row for row in sources if row['书籍网址']}
    require(online.keys() == indexed.keys(), f'Book index differs: {online.keys() ^ indexed.keys()}')
    with sqlite3.connect((WORKSPACE / 'reading/_catalog.sqlite3').as_uri() + '?mode=ro', uri=True) as db:
        require(db.execute('PRAGMA quick_check').fetchone() == ('ok',), 'Reading database')
        require(not db.execute('PRAGMA foreign_key_check').fetchall(), 'Reading references')
        memberships = db.execute('''SELECT t.material_id, w.title FROM reading_workspace_materials t
            JOIN reading_workspaces w ON w.workspace_id=t.workspace_id''').fetchall()
    pages = 0
    for key, row in indexed.items():
        book = online[key]
        require(book['title'] == row['书名'] and book['page_count'] == int(row['页数']), key)
        require(row['知识库'] in book['knowledge_bases'], key)
        mid = book['metadata']['material_id']
        groups = [title for material, title in memberships if material == mid]
        require('全部原书' in groups and any(t.startswith(row['学科']+' · ') for t in groups), key)
        pages += check_pdf(book, WORKSPACE / 'book' / ('book_' + key), client)
    print(f'OK: {len(subjects)} subjects, {len(sources)} originals, {len(documents)} documents, '
          f'{len(online)} PDF books, {pages} page links, {len(online)*3} byte ranges')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--hashes', action='store_true', help='Verify original and indexed SHA-256 digests')
    args = parser.parse_args()
    with httpx.Client(base_url='http://127.0.0.1:3782', trust_env=False, timeout=25) as client:
        check(client, args.hashes)
