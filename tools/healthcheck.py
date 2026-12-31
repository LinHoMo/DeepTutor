"""Local DeepTutor startup and health watchdog (unified Desktop\\DeepTutor build)."""
from __future__ import annotations

import concurrent.futures
from http.client import HTTPException
import json
import logging
from logging.handlers import RotatingFileHandler
import msvcrt
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
from urllib.request import ProxyHandler, build_opener

import psutil

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / 'tools'
DATA = ROOT / 'data'
BIN = ROOT / '.venv/Scripts'
LOGS = DATA / 'logs'
PROXY = DATA / 'certs/web/web-config.json'
LAUNCHER = DATA / 'user/runtime/launcher.json'
CHAT = 'http://127.0.0.1:3782/chat?dt_workspace='
CHAT_CHECKS = {
    'api': 'http://127.0.0.1:8001/health/ready',
    'chat': CHAT,
    'workspace': 'http://127.0.0.1:3782/api/settings/workspace/registrations',
}


def backup_active():
    lock = DATA / '.usb-copy.lock'
    try:
        info = lock.stat()
        return psutil.Process(int(lock.read_text('ascii').strip())).create_time() <= info.st_mtime + 1
    except FileNotFoundError:
        return False
    except psutil.NoSuchProcess:
        return False
    except psutil.AccessDenied:
        return True
    except ValueError:
        return time.time() - info.st_mtime < 30
    except OSError:
        return True


def listening(port):
    with socket.socket() as sock:
        sock.settimeout(0.35)
        return sock.connect_ex(('127.0.0.1', port)) == 0


def launcher_active():
    try:
        state = json.loads(LAUNCHER.read_bytes())
        proc = psutil.Process(int(state['pid']))
        if state.get('started_at') and proc.create_time() > float(state['started_at']) + 1:
            return False
        return 'deeptutor_cli.main' in proc.cmdline() and Path(state['home']) == ROOT
    except (psutil.Error, OSError, KeyError, TypeError, ValueError):
        return False


def start(name, args):
    if backup_active():
        return None
    env = os.environ.copy()
    env['PATH'] = str(BIN) + os.pathsep + env.get('PATH', '')
    # Prefer system Node (C:\Program Files\nodejs) over tool-local wrappers
    node_dir = str(Path(os.environ.get('ProgramFiles', r'C:\Program Files')) / 'nodejs')
    if Path(node_dir).is_dir():
        env['PATH'] = node_dir + os.pathsep + env['PATH']
    env['DEEPTUTOR_HOME'] = str(ROOT)
    logging.info('Starting %s', name)
    return subprocess.Popen(args, cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)


def ensure_web():
    if launcher_active() or (listening(3782) and listening(8001)):
        return None
    return start('Web/API', [BIN / 'deeptutor.exe', 'start', '--home', str(ROOT), '--detach', '--no-browser'])


def ensure_services(proxy_port):
    for port, script in ((8790, 'embed_server.py'), (8791, 'stt_server.py')):
        if not listening(port):
            start(script, [BIN / 'pythonw.exe', str(TOOLS / script)])
    if proxy_port and not listening(proxy_port):
        node = str(Path(os.environ.get('ProgramFiles', r'C:\Program Files')) / 'nodejs/node.exe')
        if not Path(node).is_file():
            node = shutil.which('node.exe') or 'node.exe'
        start('HTTPS', [node, str(TOOLS / 'https_proxy.js')])


def probe(item):
    name, url = item
    try:
        with build_opener(ProxyHandler({})).open(url, timeout=5) as response:
            if response.status != 200:
                return name
            if name == 'chat':
                return None if b'<title>DeepTutor</title>' in response.read(65536) else name
            data = json.load(response)
            if name == 'workspace':
                ready = any(w.get('kind') == 'general' and not w.get('archived') and
                            w.get('status') == 'ready' for w in data.get('workspaces', []))
            elif name == 'https':
                ready = data['backend']['status'] == 'online'
            else:
                ready = data.get('status') == ('ready' if name == 'api' else 'ok')
            return None if ready else name
    except (OSError, HTTPException, ValueError, KeyError, TypeError, AttributeError):
        return name


def check():
    started = time.monotonic()
    proxy_port = None
    if PROXY.exists() and (TOOLS / 'https_proxy.js').is_file():
        try:
            proxy_port = int(json.loads(PROXY.read_bytes()).get('port') or 3443)
        except (OSError, ValueError):
            proxy_port = None
    urls = {
        **CHAT_CHECKS,
        'embed': 'http://127.0.0.1:8790/health',
        'speech': 'http://127.0.0.1:8791/health',
    }
    if proxy_port:
        urls['https'] = f'https://127.0.0.1:{proxy_port}/api/system/status'
    if backup_active():
        return 0
    launcher = ensure_web()
    ensure_services(proxy_port)
    retried = False
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(urls)) as pool:
        while not backup_active():
            failed = [x for x in pool.map(probe, urls.items()) if x]
            if backup_active():
                return 0
            elapsed = time.monotonic() - started
            if not failed:
                logging.info('READY in %.1fs: %s', elapsed, ', '.join(urls))
                return 0
            if elapsed >= 240:
                logging.error('NOT READY in %.1fs: %s', elapsed, ', '.join(failed))
                return 1
            if (not retried and elapsed >= 10 and ('api' in failed or 'chat' in failed)
                    and (launcher is None or launcher.poll() is not None) and not launcher_active()):
                retried = True
                ensure_web()
            time.sleep(2)
    return 0


def run_check():
    LOGS.mkdir(parents=True, exist_ok=True)
    if backup_active():
        return 0
    with (LOGS / 'healthcheck.lock').open('a+b') as guard:
        guard.seek(0)
        try:
            msvcrt.locking(guard.fileno(), msvcrt.LK_NBLCK, 1)
        except PermissionError:
            return 0
        logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s',
                            handlers=[RotatingFileHandler(LOGS / 'healthcheck.log', maxBytes=1048576,
                                                          backupCount=1, encoding='utf8')])
        try:
            return check()
        except Exception:
            logging.exception('Health check failed')
            return 1


def open_chat():
    browser = Path(os.environ.get('ProgramFiles', r'C:\Program Files')) / 'Google/Chrome/Application/chrome_proxy.exe'
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        deadline = time.monotonic() + 240
        worker = None
        retry_at = 0
        while time.monotonic() < deadline:
            if not backup_active():
                if not any(pool.map(probe, CHAT_CHECKS.items())) and not backup_active():
                    if browser.is_file():
                        subprocess.Popen([browser, '--profile-directory=Default',
                                          '--ignore-profile-directory-if-not-exists', CHAT])
                    else:
                        os.startfile(CHAT)
                    return 0
                if (worker is None or worker.poll() is not None) and not launcher_active() and time.monotonic() >= retry_at:
                    worker = start('health check', [BIN / 'python.exe', '-B', str(Path(__file__))])
                    retry_at = time.monotonic() + 15
            time.sleep(2)
    os.startfile(str(LOGS / 'healthcheck.log'))
    return 1


if __name__ == '__main__':
    sys.exit(open_chat() if '--open-chat' in sys.argv else run_check())
