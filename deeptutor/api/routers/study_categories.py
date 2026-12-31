"""Versioned study categories for the current dashboard user and workspace."""

from collections import defaultdict
import json
from pathlib import Path
from stat import S_ISREG
from threading import Lock
from typing import Annotated
from unicodedata import normalize
from uuid import NAMESPACE_URL, uuid5

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from deeptutor.multi_user.context import get_current_user_or_none
from deeptutor.services.config.catalog_lock import catalog_lock
from deeptutor.services.file_io import atomic_write_json, read_text
from deeptutor.services.path_service import get_path_service
from deeptutor.services.workspace.context import get_workspace_scope

router = APIRouter()
_writers = defaultdict(Lock)

CategoryId = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]
RecordKey = Annotated[str, Field(min_length=1, max_length=1024, pattern=r"\S")]


class StudyCategory(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    id: CategoryId
    name: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=32, pattern=r"^[^\p{Cc}]+$"
        ),
    ]


class StudyCategories(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    revision: int = Field(ge=0)
    categories: list[StudyCategory]
    assignments: dict[RecordKey, CategoryId]

    @model_validator(mode="after")
    def validate_references(self):
        ids = {category.id for category in self.categories}
        if "-" in ids or len(ids) != len(self.categories):
            raise ValueError("分类 ID 重复或使用了保留值")
        names = {normalize("NFC", category.name).casefold() for category in self.categories}
        if len(names) != len(self.categories):
            raise ValueError("分类名称重复")
        if any(value != "-" and value not in ids for value in self.assignments.values()):
            raise ValueError("记录引用了不存在的分类")
        return self


def _storage_path(*, write: bool) -> Path:
    user = get_current_user_or_none()
    scope = get_workspace_scope()
    if user is None or scope is None or scope.account_root != user.scope.root:
        raise HTTPException(403, "缺少有效的用户或工作区")
    if write and scope.archived:
        raise HTTPException(403, "归档工作区只读")

    # Administrators may share a data root, and different owners may bind the same folder.
    key = uuid5(NAMESPACE_URL, f"deeptutor:study-categories:{user.id}:{scope.workspace_id}")
    path = get_path_service().get_user_root() / "study_categories" / f"{key.hex}.json"
    root = scope.content_root if scope.workspace_id else scope.account_root
    if not path.is_relative_to(root):
        raise ValueError("Unexpected category root")
    for item in (path, path.with_suffix(".lock")):
        if item.resolve() != item:
            raise ValueError("Redirected category path")
        try:
            info = item.lstat()
        except FileNotFoundError:
            continue
        if not S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Invalid category file")
    return path


def _unique_object(pairs: list[tuple]) -> dict:
    # JSON's usual last-key-wins behavior would silently discard conflicting data.
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return result


def _read(path: Path) -> StudyCategories:
    try:
        raw = read_text(path)
    except FileNotFoundError:
        return StudyCategories(revision=0, categories=[], assignments={})
    return StudyCategories.model_validate(json.loads(raw, object_pairs_hook=_unique_object))


def _store(response: Response, update: StudyCategories | None = None) -> StudyCategories:
    response.headers["Cache-Control"] = "private, no-store"
    try:
        path = _storage_path(write=update is not None)
        if update is None:
            return _read(path)
        # The sidecar survives replacement. Check the revision only after both locks.
        with _writers[path], catalog_lock(path):
            current = _read(path)
            if update.revision != current.revision:
                raise HTTPException(409, "分类已更新，请重新加载后再保存")
            saved = update.model_copy(update={"revision": current.revision + 1})
            atomic_write_json(path, saved.model_dump())
            return saved
    except (OSError, ValueError, RuntimeError) as exc:
        raise HTTPException(503, "学习分类存储暂不可用") from exc


@router.get("/study-categories")
def get_study_categories(response: Response) -> StudyCategories:
    return _store(response)


@router.put("/study-categories")
def put_study_categories(update: StudyCategories, response: Response) -> StudyCategories:
    return _store(response, update)
