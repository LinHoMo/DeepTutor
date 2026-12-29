"""Read-only study dashboard for the authenticated request's content workspace."""

from contextlib import closing
from datetime import datetime
import logging
from pathlib import Path
import sqlite3
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, HTTPException, Response

from deeptutor.modules.catalog import module_enabled
from deeptutor.multi_user.context import get_current_user_or_none
from deeptutor.multi_user.learning_access import learning_surface_allowed
from deeptutor.services.workspace.context import (
    current_workspace_id,
    get_workspace_scope,
    workspace_url,
)

logger = logging.getLogger(__name__)
router = APIRouter()


def _read_only(path: Path):
    connection = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=2)
    connection.row_factory = sqlite3.Row
    return closing(connection)


def _practice(timezone: str, now: float) -> tuple[int, int]:
    from deeptutor.services.path_service import get_path_service
    from deeptutor.services.practice.storage import PracticeStore

    # The normal session store constructor initializes and migrates its database.
    class ReadOnlyPracticeStore(PracticeStore):
        def connect(self):
            return _read_only(self.db_path)

    path = get_path_service().get_chat_history_db()
    if not path.exists():
        return 0, 0
    counts = ReadOnlyPracticeStore(path).overview(timezone, now=now)
    return counts["due"], counts["mistakes"]


def _tasks(today: str) -> list[dict]:
    from deeptutor.services.task_board import get_task_board_store

    # TaskBoardStore.read() runs DDL. Match workspace_board's General/NULL rule
    # without reading session links, notes or cards belonging to other workspaces.
    path = get_task_board_store(migrate_legacy=False).path
    if not path.exists():
        return []
    href = workspace_url("/kanban")
    with _read_only(path) as connection:
        rows = connection.execute(
            """SELECT id, title FROM cards
               WHERE COALESCE(workspace_id, '') = ? AND due_date = ?
                 AND archived = 0 AND status IN ('todo', 'doing')
               ORDER BY created_at, id""",
            (current_workspace_id(), today),
        )
        return [{"id": row["id"], "title": row["title"], "href": href} for row in rows]


def _books() -> list[dict]:
    from deeptutor.multi_user.book_access import accessible_books

    candidates = []
    for book, access in accessible_books():
        if book.page_count <= 0:
            continue
        # Shared books use the reader's overlay. Engine.load_progress can write
        # a blank record and, for a shared book, would read the owner's state.
        progress = access.learning.load_progress(book.id)
        if not progress or progress.book_id != book.id:
            continue
        visited = set(filter(None, progress.visited_page_ids))
        if not progress.current_page_id or progress.current_page_id not in visited:
            continue
        # mark_visited changes position without refreshing Progress.updated_at.
        try:
            stamp = (access.learning.book_root(book.id) / "progress.json").stat().st_mtime_ns
        except FileNotFoundError:
            continue
        candidates.append((stamp, book, access, progress.current_page_id, len(visited)))

    books = []
    for _, book, access, page_id, visited in sorted(candidates, key=lambda x: x[0], reverse=True):
        if access.engine.load_page(book.id, page_id) is None:
            continue
        books.append(
            {
                "id": book.id,
                "title": book.title,
                "page_id": page_id,
                "visited": visited,
                "total": book.page_count,
                "percent": round(min(100.0, visited * 100.0 / book.page_count)),
            }
        )
        if len(books) == 3:
            break
    return books


# FastAPI dispatches sync endpoints to a worker with the request ContextVars.
@router.get("/study-overview")
def study_overview(response: Response, timezone: str = "UTC") -> dict:
    response.headers["Cache-Control"] = "private, no-store"
    if get_current_user_or_none() is None or get_workspace_scope() is None:
        raise HTTPException(403, "Missing request scope")
    try:
        now = datetime.now(ZoneInfo(timezone))
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise HTTPException(422, "Unknown timezone") from exc

    result = {"due": None, "mistakes": None, "tasks": [], "books": [], "unavailable": []}
    for name, surface, modules in (
        ("practice", "chat", ("questions", "notebook")),
        ("tasks", "chat", ("server",)),
        ("books", "books", ("books",)),
    ):
        try:
            if not learning_surface_allowed(surface) or not all(module_enabled(m) for m in modules):
                result["unavailable"].append(name)
                continue
            if name == "practice":
                result["due"], result["mistakes"] = _practice(timezone, now.timestamp())
            elif name == "tasks":
                result["tasks"] = _tasks(now.date().isoformat())
            else:
                result["books"] = _books()
        except Exception as exc:
            logger.warning("Study overview unavailable: %s (%s)", name, type(exc).__name__)
            result["unavailable"].append(name)
    return result
