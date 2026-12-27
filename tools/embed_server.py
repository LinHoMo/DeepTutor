"""Local OpenAI-compatible embedding service for DeepTutor.

Serves BAAI/bge-small-zh-v1.5 (512-dim, multilingual Chinese/English) over
POST /v1/embeddings on 127.0.0.1 only. The model is cached under ../models/fastembed.

Run:  .venv\\Scripts\\python.exe tools\\embed_server.py
Env:  DEEPTUTOR_EMBED_PORT (default 8790), DEEPTUTOR_EMBED_MODEL
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODEL_NAME = os.environ.get("DEEPTUTOR_EMBED_MODEL", "BAAI/bge-small-zh-v1.5")
CACHE_DIR = str(ROOT / "models" / "fastembed")
HOST = "127.0.0.1"
PORT = int(os.environ.get("DEEPTUTOR_EMBED_PORT", "8790"))

# The model is already cached locally; never reach out to the network on start.
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

from fastembed import TextEmbedding  # noqa: E402

_model: TextEmbedding | None = None
_lock = threading.Lock()


def get_model() -> TextEmbedding:
    global _model
    if _model is None:
        _model = TextEmbedding(model_name=MODEL_NAME, cache_dir=CACHE_DIR)
    return _model


def embed_texts(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    with _lock:
        vectors = list(get_model().embed(texts))
    return [[float(x) for x in v] for v in vectors]


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "DeepTutorLocalEmbed/1.0"

    def log_message(self, fmt: str, *args) -> None:  # keep stderr quiet
        # pythonw (the Startup shortcut) has no console: sys.stderr is None.
        try:
            if sys.stderr is not None:
                sys.stderr.write("[embed] " + (fmt % args) + "\n")
                sys.stderr.flush()
        except Exception:  # noqa: BLE001
            pass

    def _send(self, code: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        try:
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionAbortedError):
            pass

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0].rstrip("/")
        if path in ("/health", "/v1/health"):
            self._send(200, {"status": "ok", "model": MODEL_NAME, "dimension": 512})
        elif path in ("/v1/models", "/models"):
            self._send(200, {"object": "list", "data": [{"id": MODEL_NAME, "object": "model", "owned_by": "local"}]})
        else:
            self._send(404, {"error": {"message": f"not found: {self.path}", "type": "invalid_request_error"}})

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0].rstrip("/")
        if path not in ("/v1/embeddings", "/embeddings"):
            self._send(404, {"error": {"message": f"not found: {self.path}", "type": "invalid_request_error"}})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            self._send(400, {"error": {"message": f"invalid JSON body: {exc}", "type": "invalid_request_error"}})
            return
        raw = body.get("input")
        if isinstance(raw, str):
            texts = [raw]
        elif isinstance(raw, list) and all(isinstance(x, str) for x in raw):
            texts = raw
        else:
            self._send(400, {"error": {"message": "input must be a string or an array of strings", "type": "invalid_request_error"}})
            return
        started = time.time()
        try:
            vectors = embed_texts(texts)
        except Exception as exc:  # noqa: BLE001
            self._send(500, {"error": {"message": f"embedding failed: {exc}", "type": "server_error"}})
            return
        data = [{"object": "embedding", "index": i, "embedding": v} for i, v in enumerate(vectors)]
        tokens = sum(max(1, len(t)) for t in texts)
        self._send(
            200,
            {
                "object": "list",
                "data": data,
                "model": body.get("model") or MODEL_NAME,
                "usage": {"prompt_tokens": tokens, "total_tokens": tokens},
            },
        )
        self.log_message("embedded %d text(s) in %.2fs", len(texts), time.time() - started)


def main() -> None:
    get_model()  # warm up before announcing readiness
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    server.daemon_threads = True
    try:
        print(f"DeepTutor local embedding service ready on http://{HOST}:{PORT}/v1/embeddings ({MODEL_NAME})", flush=True)
    except Exception:  # noqa: BLE001 - pythonw has no console
        pass
    server.serve_forever()


if __name__ == "__main__":
    main()
