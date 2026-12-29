"""Create or check a SHA-256 inventory of a stopped DeepTutor project mirror."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import sqlite3


ROOT = Path(__file__).resolve().parents[1]


def files(root):
    for folder, dirs, names in root.walk():
        if folder == root:
            dirs[:] = [name for name in dirs if name not in {'.venv', 'tmp'}]
        dirs[:] = [name for name in dirs if name != '__pycache__']
        for name in names:
            if name == '.usb-copy.lock' or name.endswith(('.pyc', '-shm')):
                continue
            yield (folder / name).relative_to(root).as_posix()


def checksum(path):
    with path.open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


def inventory(root):
    names = sorted(files(root))
    with ThreadPoolExecutor(max_workers=4) as pool:
        return dict(zip(names, pool.map(checksum, (root / name for name in names)), strict=True))


def check_databases(root, entries):
    count = 0
    for name in entries:
        if not name.endswith(('.db', '.sqlite', '.sqlite3')):
            continue
        db = root / name
        if db.stat().st_size == 0:
            continue
        if Path(str(db) + '-wal').exists() and Path(str(db) + '-wal').stat().st_size:
            raise RuntimeError(f'Uncheckpointed database: {name}')
        connection = sqlite3.connect(db.as_uri() + '?mode=ro&immutable=1', uri=True)
        try:
            if connection.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
                raise RuntimeError(f'SQLite check failed: {name}')
        finally:
            connection.close()
        count += 1
    print('SQLite OK:', count, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['capture', 'confirm', 'check'])
    parser.add_argument('backup_root', type=Path)
    args = parser.parse_args()
    usb = args.backup_root.resolve()
    if not (usb / '.usb-backup-root').is_file():
        raise RuntimeError('Missing USB backup marker')
    manifest = usb / 'SHA256.json'
    mirror = usb / 'DeepTutor'
    if args.action == 'capture':
        print('Hashing local files...', flush=True)
        entries = inventory(ROOT)
        check_databases(ROOT, entries)
        originals = Counter(value for name, value in entries.items() if name.startswith('data/source_materials/'))
        previous = mirror / 'data/source_materials'
        if previous.is_dir():
            # An older path is safe to retire only when its contents still exist locally.
            for name in files(previous):
                old = previous / name
                if not (ROOT / old.relative_to(mirror)).exists():
                    originals[checksum(old)] -= 1
            if any(n < 0 for n in originals.values()):
                raise RuntimeError('USB contains source material missing on this computer')
        temporary = manifest.with_suffix('.pending')
        temporary.write_text(json.dumps(entries, ensure_ascii=False, indent=1), encoding='utf8')
        print('Snapshot files:', len(entries), flush=True)
    elif args.action == 'confirm':
        expected = json.loads(manifest.with_suffix('.pending').read_text('utf8'))
        if expected != inventory(ROOT):
            raise SystemExit('Project changed during copy. Capture again before restarting.')
        print('Source snapshot stable', flush=True)
    else:
        pending = manifest.with_suffix('.pending')
        expected = json.loads((pending if pending.exists() else manifest).read_text('utf8'))
        print('Reading USB files...', flush=True)
        actual = inventory(mirror)
        different = [name for name in set(expected) | set(actual) if actual.get(name) != expected.get(name)]
        if different:
            raise RuntimeError(f'Mismatched files: {len(different)}. First paths: {different[:5]}')
        check_databases(mirror, actual)
        if pending.exists():
            pending.replace(manifest)
        print('Verified SHA-256:', len(actual), flush=True)


if __name__ == '__main__':
    main()
