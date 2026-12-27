"""Prepare the DeepTutor 1.7.7 chat bundle in the deployment's writable cache."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
NEXT = ROOT / 'data/user/runtime/web/.next'
CHUNKS = NEXT / 'static/chunks'
ORIGINAL = '1571-febaf1de740f7652.js'


def write_if_changed(path, data):
    if path.is_file() and path.read_bytes() == data:
        return
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_bytes(data)
    temp.replace(path)


def prepare_cache():
    # Reuse the same cache key and placeholder expansion as the packaged launcher.
    os.environ['DEEPTUTOR_HOME'] = str(ROOT)
    from deeptutor.runtime.launcher import _copy_packaged_web_if_needed, _packaged_web_dir
    from deeptutor.services.config import export_runtime_settings_to_env, load_auth_settings, load_launch_settings

    package = _packaged_web_dir()
    if not package or not (package / '.next/static/chunks' / ORIGINAL).is_file():
        raise RuntimeError('Expected DeepTutor Web 1.7.7')
    port = load_launch_settings(ROOT).backend_port
    env = export_runtime_settings_to_env(overwrite=True)
    base = env.get('NEXT_PUBLIC_API_BASE_EXTERNAL') or env.get('NEXT_PUBLIC_API_BASE')
    _copy_packaged_web_if_needed(package, home=ROOT, api_base=base or f'http://127.0.0.1:{port}',
                                 auth_enabled=bool(load_auth_settings()['enabled']))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepare', action='store_true', help='Initialize or refresh the cache before starting Web')
    if parser.parse_args().prepare:
        prepare_cache()
    source = (CHUNKS / ORIGINAL).read_text('utf8')
    voice = Path(__file__).with_name('voice_input.js').read_text('utf8')
    if source.count('let rI=function(e)') != 1 or source.count('rI.error&&') != 1:
        raise RuntimeError('Unexpected DeepTutor voice hook. Check the installed web version.')
    start = source.index('let rI=function(e)')
    end = source.index('((0,a.useCallback)(e=>{let t=rx.current?.getValue()', start)
    source = source[:start] + 'let rI=(' + voice + ')(a,th.nr,th.y0,' + source[end+1:]
    source = source.replace('t5("Record voice")', '(rI.canRecord?t5("Record voice"):"录音或选择音频转文字")')
    start = source.index('rI.error&&')
    end = source.index('children:rI.error})',start) + len('children:rI.error})')
    source = source[:start] + '''rI.error && (0,n.jsxs)("div", {
        role: "alert", className: "px-4 pb-2 text-sm text-[var(--foreground)]",
        children: [rI.error, " ", (0,n.jsx)("button", {
            type: "button", className: "underline", onClick: rI.chooseAudio, children: "选择音频"
        })]
    })''' + source[end:]
    encoded = source.encode('utf8')
    subprocess.run(['node','--check','-'],input=encoded,check=True)
    # Next marks chunk URLs immutable. Keep the vendor file for previously opened tabs.
    name = '1571-' + hashlib.sha256(encoded).hexdigest()[:16] + '.js'
    write_if_changed(CHUNKS / name, encoded)
    pattern = re.compile(rb'1571-[0-9a-f]{16}\.js')
    refs = list(CHUNKS.glob('webpack-*.js')) + [NEXT/'react-loadable-manifest.json']
    refs.extend(p for p in (NEXT/'server').rglob('*') if p.suffix in {'.html','.rsc','.js','.json'})
    found = 0
    for path in refs:
        data = path.read_bytes()
        if pattern.search(data):
            write_if_changed(path, pattern.sub(name.encode(), data))
            found += 1
    if not found:
        raise RuntimeError('Missing chat bundle references')
    print(name, found, 'references')
    from apply_study import prepare_study
    prepare_study(NEXT, write_if_changed)


if __name__ == '__main__':
    main()
