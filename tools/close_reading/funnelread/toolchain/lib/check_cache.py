"""Content-addressed cache for ``run_checks.py`` (opt-in ``--fast`` mode).

The cache key is SHA256 over:

* the content of the script(s) named in the command **and every local module
  they import** (transitively), so editing ``lib/schema.py`` invalidates
  ``validate_output.py``;
* the interpreter fingerprint (implementation + version);
* the content of every relevant input file (globbed under the results dir and
  the skill root), including chapter dispositions, children blocks, the
  release chain, capability packs and the golden records;
* optionally, the current bytes of upstream reports a check consumes
  (``extra_inputs``), so a downstream check cannot reuse a verdict computed
  from an older upstream report;
* the command arguments, with the ``--output`` path deliberately excluded so
  the same logical check has the same key regardless of where its report lands.

A cache entry stores the check's ``{returncode, ok, tail}``, the full
stdout/stderr log text, and the exact text of every ``--output`` file the check
wrote. On a hit, :func:`restore` writes those outputs back verbatim (and removes
outputs the cached run did not produce), rewrites the log file and appends
``cache=hit`` to the tail.

The default ``fast=False`` path in ``run_checks.run`` never calls this module,
so normal behavior is unchanged.
"""

from __future__ import annotations

import ast
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .source_registry import packs_directory

CACHE_VERSION = 2
CACHE_DIRNAME = ".cache"
HIT_MARKER = "cache=hit"


def _digest() -> "hashlib._Hash":
    return hashlib.sha256()


def _hash_file(path: Path) -> str:
    h = _digest()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def interpreter_fingerprint() -> str:
    """Checks are subprocesses: a different interpreter can change the verdict."""
    info = sys.version_info
    return f"{sys.implementation.name}-{info.major}.{info.minor}.{info.micro}"


def input_files(skill_root: Path, results_dir: Path) -> List[Path]:
    """All files whose content can change a check's verdict.

    ``quality/*.json`` produced by this suite is intentionally *not* included:
    those are outputs, and hashing them would turn every second run into a
    miss. Reports a check *consumes* are passed per-check via ``extra_inputs``.
    ``quality/visual-review-*.json`` are human inputs, not suite outputs, so
    they are listed explicitly.
    """
    packs = packs_directory(skill_root, results_dir)
    specs: List[Tuple[Path, str]] = [
        (results_dir, "extracted/*/content.md"),
        (results_dir, "extracted/*/content.frontmatter.md"),
        (results_dir, "extracted/*/parents.jsonl"),
        (results_dir, "extracted/*/children.jsonl"),
        (results_dir, "extracted/*/manifest.json"),
        (results_dir, "extracted/*/quality.json"),
        (results_dir, "extracted/*/structure-map.json"),
        (results_dir, "extracted/*/quality/chapter-disposition.json"),
        (results_dir, "extracted/*/quality/frontmatter-rules.json"),
        (results_dir, "extracted/*/quality/heading-provenance.json"),
        (results_dir, "extracted/*/frontmatter-rules.json"),
        (results_dir, "extracted/*/heading-provenance.json"),
        (results_dir, "asset/*.json"),
        (results_dir, "single/*.json"),
        (results_dir, "single/*.md"),
        (results_dir, "multi/*.json"),
        (results_dir, "multi/*.md"),
        (results_dir, "briefs/*.json"),
        (results_dir, "obsidian/**/*.md"),
        (results_dir, "obsidian/manifest.json"),
        (results_dir, "obsidian/.obsidian/*.json"),
        (results_dir, "reanalysis/**/*.json"),
        (results_dir, "quality/visual-review-queue.json"),
        (results_dir, "quality/visual-review-record.json"),
        (skill_root, "references/output-schema.json"),
        (skill_root, "references/chapter-brief-schema.json"),
        (skill_root, "tests/golden/**/*.json"),
        (packs, "**/*.json"),
        (packs, "**/*.md"),
    ]
    found: List[Path] = []
    for base, pattern in specs:
        base = Path(base)
        if not base.is_dir():
            continue
        found.extend(p for p in base.glob(pattern) if p.is_file())
    return sorted(set(found))


def _fingerprint_paths(paths: Iterable[Path]) -> str:
    h = _digest()
    for path in sorted(set(paths)):
        h.update(str(path).replace("\\", "/").encode("utf-8"))
        h.update(b"\0")
        h.update(_hash_file(path).encode("ascii"))
        h.update(b"\n")
    return h.hexdigest()


def inputs_hash(skill_root: Path, results_dir: Path) -> str:
    """Stable digest of the relevant input set (computed once per suite run)."""
    return _fingerprint_paths(input_files(skill_root, results_dir))


def _script_files(command: Iterable[str], skill_root: Path) -> List[Path]:
    files: List[Path] = []
    for token in command:
        if not str(token).endswith(".py"):
            continue
        path = Path(token)
        if not path.is_absolute():
            path = skill_root / path
        if path.is_file():
            files.append(path)
    return sorted(set(files))


def _module_candidates(name: str, origin: Path, scripts_root: Path) -> List[Path]:
    """Where a dotted import could live inside this repository."""
    parts = name.split(".") if name else []
    if not parts:
        return []
    rel = Path(*parts)
    return [
        scripts_root / (str(rel) + ".py"),
        scripts_root / rel / "__init__.py",
        origin.parent / (str(rel) + ".py"),
        origin.parent / rel / "__init__.py",
    ]


def local_dependencies(entry: Path, skill_root: Path) -> List[Path]:
    """Transitive local imports of a script (stdlib/third-party are ignored).

    Only modules that resolve to a file inside ``skill_root`` are followed, so
    a check's verdict is invalidated when any helper it actually uses changes.
    """
    scripts_root = Path(skill_root) / "funnelread" / "toolchain"
    seen: set[Path] = set()
    queue: List[Path] = [Path(entry)]
    while queue:
        current = queue.pop()
        current = current.resolve()
        if current in seen or not current.is_file():
            continue
        seen.add(current)
        try:
            tree = ast.parse(current.read_text(encoding="utf-8"))
        except (OSError, SyntaxError, ValueError):
            continue
        names: List[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                if node.level:  # relative import: resolve against the package
                    base = current.parent
                    for _ in range(node.level - 1):
                        base = base.parent
                    module = node.module or ""
                    names.append(".".join(p for p in [base.name, module] if p))
                    for alias in node.names:
                        candidate = base / (alias.name + ".py")
                        if candidate.is_file():
                            queue.append(candidate)
                    continue
                names.append(node.module or "")
                for alias in node.names:
                    names.append(f"{node.module}.{alias.name}" if node.module else alias.name)
        for name in names:
            for candidate in _module_candidates(name, current, scripts_root):
                if not candidate.is_file():
                    continue
                resolved = candidate.resolve()
                try:
                    resolved.relative_to(Path(skill_root).resolve())
                except ValueError:
                    continue
                queue.append(resolved)
    return sorted(seen)


def script_hash(command: Iterable[str], skill_root: Path) -> str:
    """Hash the check's own code plus every local module it imports.

    For ``python -m unittest discover -s tests`` there is no ``.py`` token, so
    the discovered tests and the scripts they cover are hashed instead -- only
    that check is invalidated by a code/test edit. ``check_cache.py`` itself is
    always included as the cache-engine fingerprint.
    """
    tokens = list(command)
    files: List[Path] = []
    for entry in _script_files(tokens, skill_root):
        files.extend(local_dependencies(entry, skill_root))
    if any(str(tokens[i]) == "-m" and i + 1 < len(tokens) for i in range(len(tokens))):
        files.extend(skill_root.glob("tests/*.py"))
        files.extend(skill_root.glob("scripts/**/*.py"))
    engine = skill_root / "funnelread" / "toolchain" / "lib" / "check_cache.py"
    if engine.is_file():
        files.append(engine)
    files = sorted(set(p for p in files if p.is_file()))
    if not files:
        return hashlib.sha256(b"no-script").hexdigest()
    return _fingerprint_paths(files)


def _normalized_args(command: Iterable[str]) -> List[str]:
    """Command tokens with the ``--output`` destination removed."""
    out: List[str] = []
    skip_value = False
    for token in command:
        token = str(token)
        if skip_value:
            skip_value = False
            out.append("<OUTPUT>")
            continue
        if token == "--output":
            skip_value = True
            out.append("--output")
            continue
        if token.startswith("--output="):
            out.append("--output=<OUTPUT>")
            continue
        out.append(token)
    return out


def compute_key(
    command: List[str],
    skill_root: Path,
    results_dir: Path,
    inputs_digest: Optional[str] = None,
    extra_inputs: Optional[Iterable[Path]] = None,
) -> str:
    """Content address for one check invocation.

    ``extra_inputs`` are files this check reads that the suite itself produces
    (upstream reports). They are hashed *at invocation time*, after the
    upstream checks ran, so a restored upstream report keeps the key stable
    while a genuinely new upstream verdict invalidates it.
    """
    h = _digest()
    h.update(f"v{CACHE_VERSION}\n".encode("ascii"))
    h.update(interpreter_fingerprint().encode("ascii"))
    h.update(b"\n")
    h.update(script_hash(command, skill_root).encode("ascii"))
    h.update(b"\n")
    h.update((inputs_digest or inputs_hash(skill_root, results_dir)).encode("ascii"))
    h.update(b"\n")
    extra = [Path(p) for p in (extra_inputs or []) if Path(p).is_file()]
    h.update(_fingerprint_paths(extra).encode("ascii") if extra else b"no-extra")
    h.update(b"\n")
    h.update(
        json.dumps(_normalized_args(command), ensure_ascii=False, sort_keys=True).encode("utf-8")
    )
    return h.hexdigest()


def output_paths(command: Iterable[str]) -> List[Path]:
    paths: List[Path] = []
    tokens = list(command)
    for i, token in enumerate(tokens):
        token = str(token)
        if token == "--output" and i + 1 < len(tokens):
            paths.append(Path(tokens[i + 1]))
        elif token.startswith("--output="):
            paths.append(Path(token.split("=", 1)[1]))
    return paths


def log_path_for(command: Iterable[str], log_dir: Path) -> Path:
    """Mirror the script-name convention used by ``run_checks.run``."""
    tokens = list(command)
    script_name = "check"
    for i, token in enumerate(tokens):
        token = str(token)
        if token.endswith(".py"):
            script_name = Path(token).stem
            break
        if token == "-m" and i + 1 < len(tokens):
            script_name = str(tokens[i + 1]).replace(".", "_")
            break
    return Path(log_dir) / f"{script_name}.log"


def cache_dir(results_dir: Path) -> Path:
    return Path(results_dir) / "quality" / CACHE_DIRNAME


def load(results_dir: Path, key: str) -> Optional[Dict[str, Any]]:
    path = cache_dir(results_dir) / f"{key}.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if data.get("key") == key else None


def store(
    results_dir: Path,
    key: str,
    entry: Dict[str, Any],
    log_content: str,
    command: List[str],
) -> None:
    output_contents: List[Optional[str]] = []
    for path in output_paths(command):
        try:
            output_contents.append(path.read_text(encoding="utf-8"))
        except OSError:
            output_contents.append(None)
    payload = {
        "key": key,
        "entry": {
            "returncode": entry["returncode"],
            "ok": entry["ok"],
            "tail": entry["tail"],
        },
        "log_content": log_content,
        "output_contents": output_contents,
    }
    directory = cache_dir(results_dir)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{key}.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )


def restore(
    cached: Dict[str, Any], command: List[str], log_dir: Optional[Path]
) -> Dict[str, Any]:
    """Rebuild an entry from a cache hit, including outputs, log and marker.

    An output the cached run did not write (``None``) is removed if present:
    leaving a previous run's file behind would let a failed check look green.
    """
    saved = cached["entry"]
    entry: Dict[str, Any] = {
        "command": " ".join(command),
        "returncode": saved["returncode"],
        "ok": saved["ok"],
        "tail": list(saved["tail"]) + [HIT_MARKER],
    }
    if log_dir is not None:
        log_dir = Path(log_dir)
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_path_for(command, log_dir)
        log_path.write_text(cached.get("log_content", ""), encoding="utf-8", newline="\n")
        entry["log"] = str(log_path)
    for path, content in zip(output_paths(command), cached.get("output_contents", [])):
        if content is None:
            if path.is_file():
                path.unlink()
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")
    return entry