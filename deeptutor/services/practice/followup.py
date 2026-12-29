"""Objective follow-ups linked to a source entry in the active Practice bank."""

from __future__ import annotations

import json
import sqlite3
from time import time

from .answers import check_answer
from .scheduler import DAY
from .storage import PracticeStore, ReviewConflict

# Use the original turn's request snapshot when available. Session preferences
# can change between questions. Imported rows have no chat session.
_ENTRY = """
    SELECT n.*, s.preferences_json, u.metadata_json, COALESCE(r.version, 0) AS review_version
    FROM notebook_entries n
    LEFT JOIN sessions s ON s.id = n.session_id
    LEFT JOIN practice_review_state r ON r.entry_id = n.id
    LEFT JOIN turns t ON t.id = n.turn_id AND t.session_id = n.session_id
    LEFT JOIN messages a ON a.id = t.assistant_message_id AND a.session_id = n.session_id
    LEFT JOIN messages u ON u.id = a.parent_message_id AND u.session_id = n.session_id
        AND u.role = 'user'
    WHERE (n.session_id IS NULL OR s.deleted_at IS NULL) AND n.result != 'voided'
"""


def _entry(conn: sqlite3.Connection, entry_id: int) -> dict:
    row = conn.execute(_ENTRY + " AND n.id = ?", (entry_id,)).fetchone()
    if row is None:
        raise LookupError("Question not found")
    return dict(row)


def _tags(conn: sqlite3.Connection, entry_id: int) -> list[str]:
    return [
        row[0]
        for row in conn.execute(
            """SELECT c.name FROM notebook_categories c JOIN notebook_entry_categories ec
               ON c.id=ec.category_id WHERE ec.entry_id=? ORDER BY c.name""",
            (entry_id,),
        )
    ]


def _object(value: str | None) -> dict:
    try:
        parsed = json.loads(value or "{}")
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _scope(entry: dict) -> tuple:
    prefs = _object(entry["preferences_json"])
    snapshot = _object(entry["metadata_json"]).get("request_snapshot")
    if not isinstance(snapshot, dict):
        snapshot = {}
    config = snapshot.get("config") or prefs.get("config") or {}
    subject = config.get("subject") if isinstance(config, dict) else None
    libraries = snapshot.get(
        "knowledgeBases", prefs.get("knowledge_bases", prefs.get("kb_name", []))
    )
    if isinstance(libraries, str):
        libraries = [libraries]
    if not isinstance(libraries, list):
        libraries = []
    return (
        snapshot.get("workspaceId", prefs.get("workspace_id", "")),
        subject or prefs.get("subject", ""),
        sorted(str(name) for name in libraries),
    )


def _objective(entry: dict) -> bool:
    options = _object(entry["options_json"])
    if not all(isinstance(v, str) for v in options.values()):
        return False
    if not options and entry["options_json"] not in ("{}", "", None):
        return False
    expected = entry["correct_answer"]
    return bool(expected) and check_answer(entry, expected) is True


def _stem(text: str) -> str:
    return "".join(text.casefold().split())


def _same_topic(conn: sqlite3.Connection, root: dict, item: dict, tags: list[str]) -> bool:
    # Imported batches have distinct synthetic material IDs. A shared explicit
    # category set can link them, whereas a filename alone cannot identify a topic.
    imported = root["origin_type"] == item["origin_type"] == "external_import"
    if not imported and root["material_id"] != item["material_id"]:
        return False
    if root["mastery_path_id"] != item["mastery_path_id"] or _scope(root) != _scope(item):
        return False
    if root["knowledge_point_id"] or item["knowledge_point_id"]:
        return root["knowledge_point_id"] == item["knowledge_point_id"]
    if root["section_id"] or item["section_id"]:
        return root["section_id"] == item["section_id"] and bool(root["material_id"])
    return bool(tags) and _tags(conn, item["id"]) == tags


def _candidate(conn: sqlite3.Connection, root: dict, tags: list[str]) -> dict | None:
    candidates = conn.execute(
        _ENTRY
        + """
        AND n.id != :id AND n.result='ungraded' AND n.is_correct=0 AND n.resolved=0
        AND n.hints_used=0 AND n.attempt_count<=1 AND TRIM(n.user_answer)=''
        AND n.user_answer_images_json IN ('', '[]') AND n.ai_verdict_json=''
        AND n.mastery_path_id=:mastery_path_id AND n.knowledge_point_id=:knowledge_point_id
        AND r.entry_id IS NULL
        AND NOT EXISTS (SELECT 1 FROM practice_review_events e WHERE e.entry_id=n.id)
        AND n.id NOT IN (SELECT a.notebook_entry_id FROM assessment_attempts a
                         WHERE a.notebook_entry_id IS NOT NULL)
        AND NOT EXISTS (SELECT 1 FROM reading_quiz_help_events h
                        WHERE h.material_id=n.material_id AND h.question_id=n.question_id)
        ORDER BY n.id
        """,  # nosec B608 - fixed query fragments and bound parameters
        root,
    )
    seen = {_stem(root["question"])}
    for row in conn.execute(
        """SELECT n.question FROM notebook_entries n
           WHERE n.result!='ungraded' OR n.hints_used>0 OR TRIM(n.user_answer)!=''
           OR EXISTS(SELECT 1 FROM practice_review_events e WHERE e.entry_id=n.id)"""
    ):
        seen.add(_stem(row[0]))
    for row in candidates:
        item = dict(row)
        if _stem(item["question"]) in seen:
            continue
        if not _same_topic(conn, root, item, tags):
            continue
        if _objective(item):
            return item
    return None


def _milestones(conn: sqlite3.Connection, root: dict, tags: list[str]) -> tuple:
    corrected = None
    if root["is_correct"] and check_answer(root, root["user_answer"]) is True:
        corrected = root["updated_at"]
    for row in conn.execute(
        """SELECT reviewed_at, answer, outcome_json FROM practice_review_events
           WHERE entry_id=? ORDER BY reviewed_at, rowid""",
        (root["id"],),
    ):
        outcome = _object(row["outcome_json"])
        if outcome.get("self_report"):
            continue
        if outcome.get("correct") is False and (
            corrected is None or row["reviewed_at"] >= corrected
        ):
            corrected = None
        elif (
            outcome.get("correct") is True
            and corrected is None
            and check_answer(root, row["answer"]) is True
        ):
            corrected = row["reviewed_at"]
    if corrected is None:
        return None, None, None

    # A deleted, hidden or re-keyed verification question cannot attest to the
    # current topic. A delayed result also needs its independent predecessor.
    independent = None
    for row in conn.execute(
        """SELECT f.stage, e.entry_id, e.reviewed_at, e.answer FROM practice_followups f
           JOIN practice_review_events e USING(request_id)
           WHERE f.root_id=? AND f.counted=1 AND f.stage!='correction'
           AND e.reviewed_at>=? ORDER BY e.reviewed_at""",
        (root["id"], corrected),
    ):
        try:
            item = _entry(conn, row["entry_id"])
        except LookupError:
            continue
        if (
            not _same_topic(conn, root, item, tags)
            or _stem(item["question"]) == _stem(root["question"])
            or not _objective(item)
            or check_answer(item, row["answer"]) is not True
        ):
            continue
        if row["stage"] == "independent":
            independent = row["reviewed_at"]
        elif independent is not None and row["reviewed_at"] >= independent + DAY:
            return corrected, independent, row["reviewed_at"]
    return corrected, independent, None


def _progress(conn: sqlite3.Connection, root: dict, now: float) -> dict:
    tags = _tags(conn, root["id"])
    topic = (
        root["knowledge_point_id"]
        or root["section_title"]
        or root["section_id"]
        or " · ".join(tags)
    )
    objective = _objective(root)
    corrected, independent, retested = (
        _milestones(conn, root, tags) if objective else (None, None, None)
    )
    due = independent + DAY if independent is not None else None
    question = reason = None
    if corrected is None:
        stage = "correction"
        if objective:
            question = root
        else:
            reason = "ungradable"
    elif retested is not None:
        stage = reason = "passed"
    elif due is not None and now < due:
        stage, reason = "retest", "waiting"
    else:
        stage = "independent" if due is None else "retest"
        if not (root["knowledge_point_id"] or (root["section_id"] and root["material_id"]) or tags):
            reason = "no_topic"
        else:
            question = _candidate(conn, root, tags)
            if question is None:
                reason = "no_fresh_question"
    visible = None
    if question is not None:
        visible = {
            key: question[key]
            for key in ("id", "question", "question_type", "material_title", "section_title")
        }
        visible["options"] = _object(question["options_json"])
        # Fresh questions have no review row to invalidate when the source changes.
        visible["version"] = int(question["updated_at"] * 1_000_000) + question["review_version"]
    return {
        "topic": topic,
        "stage": stage,
        "corrected_at": corrected,
        "independent_at": independent,
        "retested_at": retested,
        "due_at": due,
        "reason": reason,
        "question": visible,
    }


def followup(store: PracticeStore, entry_id: int) -> dict:
    with store.connect() as conn:
        conn.execute("BEGIN")
        return _progress(conn, _entry(conn, entry_id), time())


def submit_followup(
    store: PracticeStore,
    entry_id: int,
    *,
    question_id: int,
    version: int,
    request_id: str,
    answer: str,
    used_hint: bool,
) -> dict:
    if not answer.strip():
        raise ValueError("Please enter an answer")
    with store.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        now = time()
        root = _entry(conn, entry_id)
        previous = conn.execute(
            """SELECT e.entry_id, e.answer, e.outcome_json, f.* FROM practice_review_events e
               LEFT JOIN practice_followups f USING(request_id) WHERE e.request_id=?""",
            (request_id,),
        ).fetchone()
        if previous:
            if (
                previous["root_id"],
                previous["entry_id"],
                previous["version"],
                previous["answer"],
                previous["used_hint"],
            ) != (entry_id, question_id, version, answer, used_hint):
                raise ReviewConflict("This submission ID has already been used")
            item = _entry(conn, question_id)
            outcome = json.loads(previous["outcome_json"])
            correct = outcome["correct"]
            counted = bool(previous["counted"])
        else:
            progress = _progress(conn, root, now)
            question = progress["question"]
            if not question or question["id"] != question_id or question["version"] != version:
                raise ReviewConflict("The next question changed. Reload before submitting.")
            item = _entry(conn, question_id)
            correct = check_answer(item, answer)
            if correct is None:
                raise ValueError("This answer cannot be graded automatically")
            rating = "again" if not correct else "hard" if used_hint else "good"
            outcome = store.review_in_transaction(
                conn, question_id, request_id, item["review_version"], rating, answer, now
            )
            counted = correct and (progress["stage"] == "correction" or not used_hint)
            conn.execute(
                """INSERT INTO practice_followups(request_id,root_id,stage,used_hint,counted,version)
                   VALUES(?,?,?,?,?,?)""",
                (request_id, entry_id, progress["stage"], int(used_hint), int(counted), version),
            )
            if progress["stage"] == "independent" and counted:
                # Surface the original entry in the daily queue. Keep its adaptive
                # interval and review history intact until an actual review.
                conn.execute(
                    """INSERT INTO practice_retests(root_id, due_at) VALUES(?, ?)
                       ON CONFLICT(root_id) DO UPDATE SET due_at=excluded.due_at""",
                    (entry_id, now + DAY),
                )
            elif progress["stage"] == "retest" and counted:
                conn.execute("DELETE FROM practice_retests WHERE root_id=?", (entry_id,))
        return {
            "correct": correct,
            "review_due_at": outcome["due_at"],
            "counted": counted,
            "correct_answer": item["correct_answer"],
            "explanation": item["explanation"],
            "progress": _progress(conn, _entry(conn, entry_id), now),
        }
