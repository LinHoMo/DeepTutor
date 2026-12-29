"""On-demand local captions and resume points. Mount under english_course.router."""

from __future__ import annotations

from collections import defaultdict
from contextlib import contextmanager, nullcontext
from io import BytesIO
import json
import os
from pathlib import Path
from threading import Lock
import wave

from fastapi import APIRouter, Depends, HTTPException, Response
import httpx
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from deeptutor.api.routers import english_course
from deeptutor.services.config.catalog_lock import catalog_lock
from deeptutor.services.file_io import atomic_write_json, read_text
from deeptutor.services.path_service import get_path_service

_RATE = 16000
_WINDOW = 60
_STT = "http://127.0.0.1:8791/v1/audio/transcriptions"
_writers = defaultdict(Lock)


def _private(response: Response):
    response.headers.update(english_course._PRIVATE)


router = APIRouter(dependencies=[Depends(_private)])


class TranscriptRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    seconds: int = Field(strict=True, ge=0)


class ProgressRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    seconds: float = Field(strict=True, ge=0, allow_inf_nan=False)


class _Segment(BaseModel):
    model_config = ConfigDict(strict=True, allow_inf_nan=False, str_strip_whitespace=True)
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    text: str = Field(min_length=1)


_segments = TypeAdapter(list[_Segment])


def _version(info: os.stat_result) -> str:
    return f"{info.st_dev}:{info.st_ino}:{info.st_size}:{info.st_mtime_ns}"


def _lesson(lesson_id: str):
    root = english_course._root()
    if root:
        for key, path, info in english_course._videos(root):
            if key == lesson_id:
                return path, info
    raise HTTPException(404, "课程不可用")


@contextmanager
def _verified(path: Path, info: os.stat_result):
    try:
        with path.open("rb") as source:
            opened = os.fstat(source.fileno())
            if not english_course._matches(path, (info.st_dev, info.st_ino), opened):
                raise HTTPException(404, "课程不可用")
            if _version(opened) != _version(info):
                raise HTTPException(409, "课程已更新，请重新加载")
            yield source
    except OSError as exc:
        raise HTTPException(404, "课程不可用") from exc


def _duration(path: Path, info: os.stat_result) -> float:
    duration = english_course._duration(
        path, (info.st_dev, info.st_ino), info.st_size, info.st_mtime_ns
    )
    if not duration:
        raise HTTPException(422, "无法确定课程时长")
    return duration


@contextmanager
def _write_lock(target: Path):
    # Serialize local contenders before Windows creates and locks the first sidecar byte.
    with _writers[target], catalog_lock(target):
        yield


@contextmanager
def _store(name: str, *, write: bool = False):
    base = get_path_service().get_workspace_feature_dir("timed_media") / "english-course"
    target = base / f"{name}.json"
    try:
        for item in (target, target.with_suffix(".lock")):
            if item.resolve() != item or (item.exists() and item.stat().st_nlink != 1):
                raise HTTPException(503, "课程存储路径不可用")
        # The lock is stable across atomic replacement. Readers see the last complete file.
        with _write_lock(target) if write else nullcontext():
            try:
                data = json.loads(read_text(target))
            except FileNotFoundError:
                data = {}
            if not isinstance(data, dict):
                raise ValueError("Invalid course data")
            yield target, data
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise HTTPException(503, "课程存储暂不可用") from exc


def _wav(source, start: int, length: float) -> bytes:
    import av

    # Place timestamps on the requested timeline, trimming AAC seek preroll and padding.
    samples = round(length * _RATE)
    pcm = bytearray(2 * samples)
    filled = False
    options = {"protocol_whitelist": "pipe", "enable_drefs": "0"}
    try:
        with av.open(source, format="mp4", options=options) as clip:
            audio = clip.streams.audio[0]
            origin = (clip.start_time or 0) / av.time_base + start
            clip.seek(int(origin / audio.time_base), stream=audio, backward=True)
            resampler = av.AudioResampler(format="s16", layout="mono", rate=_RATE)

            def copy_frame(frame):
                nonlocal filled
                offset = frame.pts - round(origin * _RATE)
                left, right = max(0, offset), min(samples, offset + frame.samples)
                if right > left:
                    data = memoryview(frame.planes[0])
                    pcm[2 * left : 2 * right] = data[2 * (left - offset) : 2 * (right - offset)]
                    filled = True

            for frame in clip.decode(audio):
                for output in resampler.resample(frame):
                    copy_frame(output)
                if frame.time + frame.samples / frame.sample_rate >= origin + length:
                    break
            for output in resampler.resample(None):
                copy_frame(output)
    except (av.error.FFmpegError, IndexError, TypeError, ValueError, OSError) as exc:
        raise HTTPException(422, "无法解码课程音轨") from exc
    if not filled:
        raise HTTPException(422, "该片段无可用音轨")
    buffer = BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setparams((1, 2, _RATE, 0, "NONE", "NONE"))
        wav.writeframes(pcm)
    return buffer.getvalue()


def _recognize(wav: bytes, start: int, length: float) -> list[dict]:
    try:
        response = httpx.post(
            _STT,
            files={"file": ("clip.wav", wav, "audio/wav")},
            data={"model": "sensevoice-small", "response_format": "verbose_json"},
            timeout=httpx.Timeout(90, connect=3),
            trust_env=False,
            follow_redirects=False,
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise HTTPException(503, "本机转写服务暂不可用") from exc
    try:
        parts = _segments.validate_python(response.json()["segments"])
        result = []
        for part in parts:
            if part.start >= length or not part.start < part.end <= length + 0.01:
                raise ValueError("Invalid segment bounds")
            result.append(
                {
                    "start": start + part.start,
                    "end": start + min(length, part.end),
                    "text": part.text,
                }
            )
        return sorted(result, key=lambda segment: segment["start"])
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(502, "本机转写返回了无效的片段") from exc


@router.post("/english-courses/{lesson_id}/transcript")
def transcribe(lesson_id: str, request: TranscriptRequest):
    path, info = _lesson(lesson_id)
    duration = _duration(path, info)
    if request.seconds >= duration:
        raise HTTPException(422, "转写位置超出课程时长")
    start = request.seconds // _WINDOW * _WINDOW
    length = min(_WINDOW, duration - start)
    with _store(lesson_id, write=True) as (target, data):
        windows = data["windows"] if data.get("version") == _version(info) else {}
        with _verified(path, info) as source:
            if str(start) in windows:
                return {"segments": windows[str(start)]}
            wav = _wav(source, start, length)
        segments = _recognize(wav, start, length)
        with _verified(path, info):
            windows[str(start)] = segments
        atomic_write_json(target, {"version": _version(info), "windows": windows})
        return {"segments": segments}


@router.get("/english-courses/{lesson_id}/transcript")
def transcript(lesson_id: str):
    path, info = _lesson(lesson_id)
    with _store(lesson_id) as (_, data), _verified(path, info):
        windows = data["windows"] if data.get("version") == _version(info) else {}
        return {"segments": [row for key in sorted(windows, key=int) for row in windows[key]]}


@router.put("/english-courses/{lesson_id}/progress")
def save_progress(lesson_id: str, request: ProgressRequest):
    path, info = _lesson(lesson_id)
    if request.seconds > _duration(path, info):
        raise HTTPException(422, "续播位置超出课程时长")
    with _store("progress", write=True) as (target, data):
        with _verified(path, info):
            # Keep update order so removing a lesson restores the previous last item.
            data.pop(lesson_id, None)
            data[lesson_id] = {"version": _version(info), "seconds": request.seconds}
        atomic_write_json(target, data)
    return {"seconds": request.seconds}


@router.get("/english-progress")
def progress():
    root = english_course._root()
    if not root:
        return {"positions": {}, "last": ""}
    with _store("progress") as (_, data):
        versions = {
            key: _version(info) for key, _, info in english_course._videos(root) if key in data
        }
        positions = {
            key: row["seconds"]
            for key, row in data.items()
            if key in versions and row["version"] == versions[key]
        }
    return {"positions": positions, "last": next(reversed(positions), "")}
