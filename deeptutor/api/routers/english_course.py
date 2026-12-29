"""Read-only English I courses for the general dashboard."""

from __future__ import annotations

from contextlib import AsyncExitStack, asynccontextmanager
from functools import lru_cache
import hashlib
import os
from pathlib import Path
import re
import stat
import struct
from urllib.parse import urlsplit

import anyio
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse

from deeptutor.api.routers import auth
from deeptutor.multi_user.session_handoff import is_loopback_host
from deeptutor.runtime.home import DEEPTUTOR_HOME_ENV, get_runtime_home
from deeptutor.services.workspace.context import current_workspace_id

_COURSE = "2027年考研学丞英语全程班【刘晓燕】"
_STAGES = ("01.基础补弱", "02.基础夯实", "03.基础拔高", "04.技巧抢分")
_PRIVATE = {"Cache-Control": "private, no-store"}


async def _require_local_single_user(request: Request) -> None:
    # require_admin grants every caller an admin identity when auth is disabled.
    if auth.AUTH_ENABLED:
        return
    try:
        origin = request.headers.get("origin")
        host = request.headers.get("x-deeptutor-frontend-host") or request.url.hostname
        if (
            request.client
            and is_loopback_host(request.client.host)
            and is_loopback_host(host or "")
            and (not origin or is_loopback_host(urlsplit(origin).hostname or ""))
        ):
            return
    except ValueError:
        pass
    raise HTTPException(403, "Local access required")


router = APIRouter(dependencies=[Depends(auth.require_admin), Depends(_require_local_single_user)])


def _plain_stat(path: Path) -> os.stat_result | None:
    try:
        info = path.lstat()
    except OSError:
        return None
    if stat.S_ISLNK(info.st_mode):
        return None
    if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return None
    return info


def _directory(path: Path) -> bool:
    info = _plain_stat(path)
    return info is not None and stat.S_ISDIR(info.st_mode)


def _root() -> Path | None:
    if current_workspace_id() or not os.getenv(DEEPTUTOR_HOME_ENV, "").strip():
        return None
    try:
        home = get_runtime_home()
        root = home.parent / _COURSE
        if home.is_dir() and _directory(root):
            return root
    except (OSError, RuntimeError, ValueError):
        pass
    return None


def _natural(path: Path) -> list:
    return [int(s) if s.isdecimal() else s.casefold() for s in re.split(r"(\d+)", path.name)]


def _children(folder: Path) -> list[Path]:
    if not _directory(folder):
        return []
    try:
        return sorted(folder.iterdir(), key=_natural)
    except OSError:
        return []


def _videos(root: Path):
    for stage in _STAGES:
        for group in _children(root / stage):
            for path in _children(group):
                if path.suffix.casefold() != ".mp4":
                    continue
                info = _plain_stat(path)
                if info and stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                    relative = path.relative_to(root).as_posix()
                    lesson_id = hashlib.sha256(relative.encode("utf-8")).hexdigest()[:32]
                    yield lesson_id, path, info


def _matches(path: Path, identity: tuple[int, int], opened: os.stat_result) -> bool:
    # Verify the opened handle even if a parent was redirected after enumeration.
    try:
        return (
            identity == (opened.st_dev, opened.st_ino)
            and opened.st_nlink == 1
            and path.resolve(strict=True) == path
            and os.path.samestat(path.lstat(), opened)
        )
    except (OSError, RuntimeError):
        return False


@lru_cache(maxsize=1024)
def _duration(
    path: Path, identity: tuple[int, int], size_bytes: int, mtime_ns: int
) -> float | None:
    """Skip media payloads and read the first movie header. Cache by file revision."""
    try:
        with path.open("rb", buffering=0) as stream:
            if not _matches(path, identity, os.fstat(stream.fileno())):
                return None
            for _ in range(64):
                offset = stream.tell()
                size, kind = struct.unpack(">I4s", stream.read(8))
                if size == 1:
                    size = struct.unpack(">Q", stream.read(8))[0]
                end = offset + size if size else size_bytes
                if end < stream.tell() or end > size_bytes:
                    return None
                if kind == b"moov":
                    header = stream.read(min(44, end - stream.tell()))
                    if header[4:8] != b"mvhd" or header[8:9] not in (b"\0", b"\1"):
                        return None
                    if header[8] == 1:
                        scale, ticks = struct.unpack_from(">IQ", header, 28)
                    else:
                        scale, ticks = struct.unpack_from(">II", header, 20)
                    return ticks / scale if scale and ticks else None
                stream.seek(end)
    except (OSError, struct.error):
        return None
    return None


def _label(name: str) -> str:
    return re.sub(r"^\d+\.\s*_*", "", name).removesuffix(".mp4").strip() or name


@router.get("/english-courses")
def english_courses(response: Response) -> dict:
    response.headers.update(_PRIVATE)
    root = _root()
    if root is None:
        return {"lessons": []}
    return {
        "lessons": [
            {
                "id": lesson_id,
                "title": _label(path.stem),
                "stage": _label(path.parent.parent.name),
                "group": _label(path.parent.name),
                "duration": _duration(
                    path, (info.st_dev, info.st_ino), info.st_size, info.st_mtime_ns
                ),
            }
            for lesson_id, path, info in _videos(root)
        ]
    }


class _CourseVideo(FileResponse):
    """Validate the handle Starlette will actually use for full and Range reads."""

    def __init__(self, path: Path, info: os.stat_result):
        super().__init__(path, media_type="video/mp4", headers=_PRIVATE)
        self.identity = (info.st_dev, info.st_ino)

    @asynccontextmanager
    async def _open_file(self):
        async with AsyncExitStack() as stack:
            try:
                stream, opened = await stack.enter_async_context(super()._open_file())
            except (OSError, RuntimeError) as exc:
                raise HTTPException(404, "Lesson unavailable") from exc
            if not await anyio.to_thread.run_sync(_matches, self.path, self.identity, opened):
                raise HTTPException(404, "Lesson unavailable")
            yield stream, opened

    async def __call__(self, scope, receive, send):
        # A server-side pathsend would reopen the name after our handle check.
        extensions = dict(scope.get("extensions", {}))
        extensions.pop("http.response.pathsend", None)
        await super().__call__({**scope, "extensions": extensions}, receive, send)


@router.get("/english-courses/{lesson_id}/video")
def english_video(lesson_id: str) -> FileResponse:
    root = _root()
    if root and re.fullmatch(r"[0-9a-f]{32}", lesson_id):
        for key, path, info in _videos(root):
            if key == lesson_id:
                return _CourseVideo(path, info)
    raise HTTPException(404, "Lesson unavailable")
