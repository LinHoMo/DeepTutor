"""Refresh the four plain Windows application folders next to DeepTutorBackup."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import tomllib

from verify_usb import ROOT, checksum


HOME = Path.home()
MAGPIE = HOME / '.config/magpie'
PROGRAM = Path(os.environ['LOCALAPPDATA']) / 'Programs/magpie'
DSH = HOME / '.dsh'
CODEX = HOME / '.codex'
EASYTIER = Path(os.environ['ProgramFiles']) / 'EasyTier'
APPS = ('Magpie', 'DSH', 'Codex', 'EasyTier')


def regular(path):
    if path.is_symlink() or path.is_junction() or path.suffix.lower() in {'.lnk', '.url'}:
        raise ValueError(f'Unexpected link: {path}')
    return path.is_file()


def magpie_files():
    for name in ('magpie.com', 'magpie.exe'):
        yield 'Magpie/Program/' + name, PROGRAM / name
    settings = (
        'providers.json profiles.json settings.json library.json applied.json shared-library.json '
        'plugins.json plugins.yml plugin-tools.json plugin-providers.json library/plugin-native.json '
        'mcp-hub-servers.json group-history.json stash.json caller-keys.json distill.json '
        'dsh-routes.json turn-rules.json auto-picks.json'
    )
    for name in settings.split():
        yield 'Magpie/config/' + name, MAGPIE / name
    for name in ('library/skills', 'library/instruction-sets', 'memory', 'plugins'):
        folder = MAGPIE / name
        if not folder.is_dir() or folder.resolve() != folder:
            raise ValueError(f'Missing or linked folder: {folder}')
        for path in sorted(folder.rglob('*')):
            if not regular(path) or '__pycache__' in path.parts:
                continue
            if '.bak' in path.name or path.name.endswith(('.pyc', '.json.lock')):
                continue
            yield 'Magpie/config/' + path.relative_to(MAGPIE).as_posix(), path


def agent_files():
    for name in ('.env', 'AGENTS.md', 'prompt-inject.md', 'settings.yaml'):
        yield 'DSH/' + name, DSH / name
    for profile in ('desktop-web', 'web', 'headless'):
        base = 'profiles/' + profile + '/'
        for name in ('cordis.patch.yml', 'cordis.yml', 'package.json', 'pnpm-workspace.yaml'):
            src = DSH / base / name
            if profile == 'desktop-web' and name == 'cordis.patch.yml':
                # The reconnect helper generates a fresh browser pairing code on the new PC.
                template, count = re.subn(rb'(?m)^    token: [^\r\n]+',
                                          b'    token: @NEW_BROWSER_TOKEN@', src.read_bytes())
                if count != 1:
                    raise ValueError('Check desktop-web browser pairing settings')
                yield 'DSH/' + base + name, template
            else:
                yield 'DSH/' + base + name, src
    desktop = DSH / 'profiles/desktop-web'
    for name in ('.npmrc', 'pnpm-lock.yaml'):
        yield 'DSH/profiles/desktop-web/' + name, desktop / name
    deps = json.loads((desktop / 'package.json').read_bytes())['dependencies']
    package = (desktop / deps['dsh-purge-community'].removeprefix('file:')).resolve(strict=True)
    if not package.is_relative_to(DSH / 'dsh-purge-community/pkgs') or package.suffix != '.tgz':
        raise ValueError('Check DSH local package location')
    yield 'DSH/' + package.relative_to(DSH).as_posix(), package

    if checksum(CODEX / 'AGENTS.md') != checksum(DSH / 'AGENTS.md'):
        yield 'Codex/AGENTS.md', CODEX / 'AGENTS.md'
    yield 'Codex/magpie-desktop-models.json', CODEX / 'magpie-desktop-models.json'
    lines = (CODEX / 'config.toml').read_text('utf-8-sig').splitlines(keepends=True)
    config = ''.join(line for line in lines if not line.lstrip().startswith('experimental_bearer_token')
                     and 'x-openai-actor-authorization' not in line.lower())
    tomllib.loads(config)
    yield 'Codex/config-reference.toml', config.encode('utf-8')


def easytier_files():
    for path in sorted(EASYTIER.rglob('*')):
        if regular(path):
            yield 'EasyTier/Program/' + path.relative_to(EASYTIER).as_posix(), path
    yield 'EasyTier/config.toml', Path(os.environ['ProgramData']) / 'EasyTier/config.toml'
    service = subprocess.check_output(['sc.exe', 'qc', 'easytier'], encoding='oem')
    version = subprocess.check_output([EASYTIER / 'easytier-core.exe', '--version'], encoding='utf8')
    yield 'EasyTier/service-info.txt', (service + '\nversion=' + version).encode('utf-8-sig')


def publish(path, data, digest):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        temp = Path(output.name)
        output.write(data)
    try:
        if checksum(temp) != digest:
            raise IOError(f'Copy failed: {path}')
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def update(backup):
    if not (backup / '.usb-backup-root').read_text('utf-8-sig').startswith('DeepTutor USB backup root'):
        raise ValueError('Invalid USB backup marker')
    root = backup.parent if backup.parts[1:] == ('Backup', 'DeepTutorBackup') else backup / 'Environment'
    manifest = root / 'files.json'
    if regular(manifest):
        previous = json.loads(manifest.read_bytes())['sha256']
    else:
        previous = {}

    sources = dict(magpie_files())
    sources.update(agent_files())
    sources.update(easytier_files())
    hashes = {}
    for name, source in sources.items():
        if isinstance(source, bytes):
            hashes[name] = hashlib.sha256(source).hexdigest()
        elif regular(source):
            hashes[name] = checksum(source)
        else:
            raise FileNotFoundError(source)

    # Only retire files that still match our previous manifest. Check for conflicts first.
    current = {}
    for app in APPS:
        folder = root / app
        if folder.resolve() != folder:
            raise ValueError(f'Unexpected linked directory: {folder}')
        for path in folder.rglob('*'):
            if regular(path):
                name = path.relative_to(root).as_posix()
                current[name] = checksum(path)
                if current[name] not in (previous.get(name), hashes.get(name)):
                    raise ValueError(f'Unmanaged or edited USB file: {name}')

    for name, source in sources.items():
        if current.get(name) != hashes[name]:
            publish(root / name, source if isinstance(source, bytes) else source.read_bytes(), hashes[name])
    for name, digest in hashes.items():
        if checksum(root / name) != digest:
            raise IOError(f'USB verification failed: {name}')
    for name in current.keys() - hashes.keys():
        path = root / name
        if checksum(path) != previous[name]:
            raise ValueError(f'USB file changed during backup: {name}')
        path.unlink()
    info = {'paths': {'magpie': str(PROGRAM / 'magpie.exe'), 'dt': str(ROOT)}, 'sha256': hashes}
    if 'Codex/AGENTS.md' not in hashes:
        info['shared'] = {'Codex/AGENTS.md': 'DSH/AGENTS.md'}
    data = json.dumps(info, ensure_ascii=False, indent=2).encode('utf8')
    publish(manifest, data, hashlib.sha256(data).hexdigest())
    print(f'Verified app files: {len(hashes)} in {root}', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('backup_root', type=Path)
    update(parser.parse_args().backup_root.resolve(strict=True))
