"""Local Math I drills share the native question bank and review scheduler."""

from functools import lru_cache
import json
import time
from typing import Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

from deeptutor.runtime.home import get_runtime_home
from deeptutor.services.practice.answers import check_answer
from deeptutor.services.practice.importing import normalize_question
from deeptutor.services.practice.storage import PracticeStore, ReviewConflict
from deeptutor.services.session import get_sqlite_session_store

router = APIRouter()
ORIGIN = "math-one-drills"


class Submission(BaseModel, extra="forbid"):
    answer: Literal["A", "B", "C", "D"]
    version: int = Field(ge=0)
    request_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{16,100}$")


@lru_cache(maxsize=2)
def _load(path, revision):
    topics = json.loads(path.read_bytes())
    questions = {}
    for topic in topics:
        for item in topic["items"]:
            row = normalize_question(
                {
                    **item,
                    "correct_answer": "ABCD"[item["answer"]],
                    "tags": ["考研数学一", topic["subject"], topic["title"]],
                }
            )
            item["id"] = row["question_id"]
            questions[item["id"]] = row
    return topics, questions


def _catalog():
    path = get_runtime_home() / "tools" / "math_topics.json"
    try:
        return _load(path, path.stat().st_mtime_ns)
    except (OSError, ValueError, KeyError, IndexError) as exc:
        raise HTTPException(503, "专项题目暂时不可用") from exc


def _store():
    return PracticeStore(get_sqlite_session_store().db_path)


@router.get("/math-one")
def topics(response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    catalog, _ = _catalog()
    with _store().connect() as conn:
        rows = conn.execute(
            """SELECT n.question_id, n.id, r.version, r.due_at, n.is_correct,
                      (SELECT outcome_json FROM practice_review_events e WHERE e.entry_id=n.id
                       ORDER BY reviewed_at DESC, rowid DESC LIMIT 1) AS latest
               FROM notebook_entries n LEFT JOIN practice_review_state r ON r.entry_id=n.id
               WHERE n.origin_type='external_import' AND n.origin_ref=? AND n.turn_id=''""",
            (ORIGIN,),
        )
        history = {}
        for row in rows:
            latest = json.loads(row["latest"] or "{}")
            correct = latest.get("correct")
            if correct is None:
                correct = latest.get("mastered", bool(row["is_correct"]))
            history[row["question_id"]] = {
                "entry_id": row["id"],
                "correct": correct,
                "version": row["version"] or 0,
                "due_at": row["due_at"],
            }
    return {
        "topics": [
            {
                **topic,
                "items": [
                    {
                        "id": item["id"],
                        "question": item["question"],
                        "options": item["options"],
                        **history.get(item["id"], {"version": 0}),
                    }
                    for item in topic["items"]
                ],
            }
            for topic in catalog
        ]
    }


def _entry(conn, row, answer, correct, now):
    # Only submitted questions enter the bank. A retry uses the same identity.
    subject, topic = row["tags"][1:]
    cursor = conn.execute(
        """INSERT INTO notebook_entries (
             session_id,origin_type,origin_ref,question_id,question,question_type,options_json,
             correct_answer,explanation,user_answer,source,result,assessment_type,is_correct,
             created_at,updated_at,material_title,material_id,section_title,section_id)
           VALUES (NULL,'external_import',?,?,?,?,?,?,?,?,'import',?,'quiz',?,?,?,?,?,?,?)
           ON CONFLICT(origin_type,origin_ref,turn_id,question_id) DO NOTHING""",
        (
            ORIGIN,
            row["question_id"],
            row["question"],
            row["question_type"],
            json.dumps(row["options"], ensure_ascii=False),
            row["correct_answer"],
            row["explanation"],
            answer,
            "correct" if correct else "incorrect",
            int(correct),
            now,
            now,
            "数学一专项 · " + subject,
            ORIGIN,
            topic,
            topic,
        ),
    )
    if cursor.rowcount == 1:
        entry_id = cursor.lastrowid
        for tag in row["tags"]:
            conn.execute(
                "INSERT OR IGNORE INTO notebook_categories(name,created_at) VALUES(?,?)", (tag, now)
            )
            conn.execute(
                """INSERT INTO notebook_entry_categories(entry_id,category_id)
                   SELECT ?,id FROM notebook_categories WHERE name=?""",
                (entry_id, tag),
            )
        return entry_id
    current = conn.execute(
        """SELECT * FROM notebook_entries WHERE origin_type='external_import'
           AND origin_ref=? AND turn_id='' AND question_id=?""",
        (ORIGIN, row["question_id"]),
    ).fetchone()
    if (
        current["question"] != row["question"]
        or current["correct_answer"] != row["correct_answer"]
        or json.loads(current["options_json"]) != row["options"]
    ):
        raise HTTPException(409, "题库内容已变更，请在题库中核对")
    return current["id"]


@router.post("/math-one/{question_id}")
def answer_question(question_id: str, submission: Submission):
    _, questions = _catalog()
    row = questions.get(question_id)
    if row is None:
        raise HTTPException(404, "请刷新专项题目")
    correct = check_answer(row, submission.answer)
    now = time.time()
    store = _store()
    with store.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        entry_id = _entry(conn, row, submission.answer, correct, now)
        try:
            review = store.review_in_transaction(
                conn,
                entry_id,
                submission.request_id,
                submission.version,
                "good" if correct else "again",
                submission.answer,
                now,
            )
        except ReviewConflict as exc:
            raise HTTPException(409, "该题进度已更新，请刷新后再作答") from exc
    return {
        "entry_id": entry_id,
        "correct": review["correct"],
        "version": review["version"],
        "due_at": review["due_at"],
        "answer": row["correct_answer"],
        "explanation": row["explanation"],
    }
