"""Check the installed DeepTutor wheels, or apply the reviewed fork delta offline."""

import argparse
import hashlib
from importlib.metadata import distribution
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
VERSION = "1.7.7"
PATCH = ROOT / "tools" / "patches" / f"deeptutor-{VERSION}.patch"
FORK = "LinHoMo/DeepTutor"
SHARED = (
    "requirements.lock",
    "tools/sync_deeptutor.py",
    "tools/patches/deeptutor-1.7.7.patch",
    "tools/healthcheck.ps1",
    "tools/healthcheck.py",
    "tools/run_hidden.vbs",
    "tools/memory_consolidate.ps1",
    "tools/apply_voice.py",
    "tools/apply_study.py",
    "tools/chapter_study.js",
    "tools/practice_followup.js",
    "tools/voice_input.js",
    "tools/idle_worker.py",
    "tools/stt_server.py",
    "tools/embed_server.py",
    "tools/winocr_pages.ps1",
    "tools/ppt_legacy_text_extract.py",
    "docs/local-deployment.md",
    "docs/社区学习改进措施调研.md",
    "docs/社区改装对比与图检索评估.md",
    "setup.json",
    "embedding-setup.json",
)


def blob(data: bytes) -> str:
    return hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()


def check_github(site: Path) -> None:
    """Compare the public fork with upstream, then hash local files without uploading them."""
    def api(path: str) -> dict:
        return json.loads(subprocess.check_output(["gh", "api", f"repos/{FORK}/{path}"]))

    revision = api("git/ref/heads/main")["object"]["sha"]
    comparison = api(f"compare/HKUDS:main...{revision}")
    tree = api(f"git/trees/{revision}?recursive=1")
    if tree["truncated"]:
        raise SystemExit("GitHub returned an incomplete tree")
    remote = {item["path"]: item["sha"] for item in tree["tree"] if item["type"] == "blob"}
    files = {name: ROOT / name for name in SHARED}
    for name in remote:
        if name.startswith(("deeptutor/", "deeptutor_cli/")) and name.endswith(".py"):
            if "/tests/" not in name:
                files[name] = site / name
    mismatches = []
    for name, path in files.items():
        if not path.is_file() or blob(path.read_bytes().replace(b"\r\n", b"\n")) != remote.get(name):
            mismatches.append(name)
    behind = comparison["behind_by"]
    print(f"{FORK}@{revision[:12]}  upstream behind={behind}  files={len(files)}")
    if mismatches:
        print(f"Different or missing files ({len(mismatches)}):", *mismatches[:20], sep="\n")
    if mismatches or behind:
        raise SystemExit("Review the differences before updating.")
    print("GitHub and local files match.")


def sync(site: Path, apply: bool) -> None:
    changes = re.split(r"(?m)(?=^diff --git )", PATCH.read_text(encoding="utf-8"))[1:]
    if not changes:
        raise SystemExit("Missing patch entries")
    chains = {}
    pending = []
    for change in changes:
        header = re.match(
            r"diff --git a/(deeptutor/[\w/]+\.py) b/\1\n(new file mode 100644\n)?"
            r"index ([a-f0-9]{40})\.\.([a-f0-9]{40})(?: 100644)?\n",
            change,
        )
        if not header:
            raise SystemExit("Invalid patch header")
        name, new_file, before, after = header.groups()
        target = site / name
        if bool(new_file) != (before == "0" * 40):
            raise SystemExit(f"Invalid file mode: {name}")
        if target.is_symlink() or target.resolve() != target:
            raise SystemExit(f"Missing or invalid package file: {name}")
        steps = chains.setdefault(target, [])
        if steps and steps[-1][1] != before:
            raise SystemExit(f"Discontinuous patch history: {name}")
        steps.append((before, after, change))

    # A deployment can already have a previous revision of the same patch.
    for target, steps in chains.items():
        current = blob(target.read_bytes()) if target.is_file() else "0" * 40
        if current == steps[-1][1]:
            continue
        for index, (before, _, _) in enumerate(steps):
            if current == before:
                pending.append("".join(step[2] for step in steps[index:]))
                break
        else:
            raise SystemExit(f"Local edits or incompatible wheel: {target.relative_to(site)}")
    print(f"DeepTutor {VERSION}  files={len(chains)}  pending={len(pending)}")
    if not pending:
        return
    if not apply:
        raise SystemExit("Run with --apply to install the reviewed changes.")
    # Git unlinks the old file before creating the new one, preserving uv cache hardlinks.
    relative = site.relative_to(ROOT).as_posix()
    command = ["git", "-c", "core.autocrlf=false", "apply", f"--directory={relative}"]
    patch = "".join(pending).encode("utf-8")
    for args in (["--check"], []):
        subprocess.run([*command, *args, "-"], cwd=ROOT, input=patch, check=True)
    for target, steps in chains.items():
        if blob(target.read_bytes()) != steps[-1][1]:
            raise SystemExit(f"Verification failed: {target}")
    print("Verified. Restart the backend to load the changes.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="install missing local changes")
    parser.add_argument("--github", action="store_true", help="compare against GitHub via gh")
    args = parser.parse_args()
    site = Path(distribution("deeptutor").locate_file("")).resolve()
    if not site.is_relative_to((ROOT / ".venv").resolve()):
        raise SystemExit("Use this deployment's .venv Python")
    for line in (ROOT / "requirements.lock").read_text(encoding="utf-8-sig").splitlines():
        if line.startswith("deeptutor"):
            name, pin = line.split("==")
            if pin != VERSION or distribution(name).version != pin:
                raise SystemExit(f"Expected {name}=={VERSION}")
    sync(site, args.apply)
    if args.github:
        check_github(site)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
