"""Native Practice grading must distinguish correction from transfer and retention."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import uuid

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.api.routers import practice
from deeptutor.services.practice import followup
from deeptutor.services.practice.importing import normalize_question
from deeptutor.services.practice.scheduler import DAY
from deeptutor.services.practice.storage import PracticeStore
from deeptutor.services.session.sqlite_store import SQLiteSessionStore


@pytest.fixture
def bank(tmp_path, monkeypatch):
    sessions = SQLiteSessionStore(tmp_path / "bank.db")
    store = PracticeStore(sessions.db_path)
    monkeypatch.setattr(practice, "get_sqlite_session_store", lambda: sessions)
    app = FastAPI()
    app.include_router(practice.router, prefix="/practice")
    with TestClient(app) as client:
        yield client, store, sessions


def seed(sessions, name, session="mechanics", **changes):
    async def insert():
        await sessions.ensure_notebook_session(session, session)
        item = {
            "question_id": name,
            "question": f"Question {name}",
            "correct_answer": "B",
            "question_type": "single_choice",
            "options": {"A": "1", "B": "2"},
            "explanation": "Two",
            "knowledge_point_id": "forces",
            "mastery_path_id": "intro",
            "material_id": "textbook",
            "result": "ungraded",
            **changes,
        }
        await sessions.upsert_notebook_entries(session, [item])
        return (await sessions.find_notebook_entry(session, name))["id"]

    return asyncio.run(insert())


def path(entry_id):
    return f"/practice/questions/{entry_id}/followup"


def submission(progress, **changes):
    item = progress["question"]
    assert "correct_answer" not in item and "explanation" not in item
    return {
        "question_id": item["id"],
        "version": item["version"],
        "answer": "B",
        "request_id": uuid.uuid4().hex,
        **changes,
    }


def test_correction_transfer_and_delayed_retest(bank, monkeypatch):
    client, store, sessions = bank
    now = 2_000_000_000
    monkeypatch.setattr(followup, "time", lambda: now)
    root = seed(sessions, "base", result="incorrect", user_answer="A")
    hinted, wrong, first, second = [seed(sessions, str(n)) for n in range(4)]
    url = path(root)
    progress = client.get(url).json()
    assert progress["stage"] == "correction"
    retry = submission(progress)
    with ThreadPoolExecutor(max_workers=2) as pool:
        one, two = pool.map(lambda _: client.post(url, json=retry).json(), range(2))
    assert one == two and one["correct"] and one["counted"]
    assert store.state(root)["review_count"] == 1
    assert asyncio.run(sessions.get_notebook_entry(root))["user_answer"] == "A"
    assert client.post(url, json={**retry, "used_hint": True}).status_code == 409
    assert client.post(url, json=submission(progress)).status_code == 409
    progress = one["progress"]
    assert progress["stage"] == "independent" and progress["corrected_at"] == now
    assert progress["question"]["id"] == hinted
    response = client.post(url, json=submission(progress, used_hint=True)).json()
    assert response["correct"] and not response["counted"]
    progress = response["progress"]
    assert progress["question"]["id"] == wrong and progress["independent_at"] is None
    response = client.post(url, json=submission(progress, answer="A")).json()
    assert response["correct"] is False and response["progress"]["question"]["id"] == first
    assert store.state(wrong)["is_mistake"] == 1
    progress = client.post(url, json=submission(response["progress"])).json()["progress"]
    assert progress["stage"] == "retest" and progress["due_at"] == now + DAY
    assert progress["independent_at"] == now and progress["question"] is None
    now += DAY - 1
    assert root not in store.queue("UTC", now=now)
    assert root in store.queue("UTC", now=now + 1)
    assert client.get(url).json()["reason"] == "waiting"
    assert (
        client.post(
            url, json={**retry, "question_id": second, "request_id": uuid.uuid4().hex}
        ).status_code
        == 409
    )
    now += 1
    progress = client.get(url).json()
    assert progress["question"]["id"] == second
    passed = client.post(url, json=submission(progress)).json()["progress"]
    assert passed["stage"] == "passed" and passed["retested_at"] == now
    assert root not in store.queue("UTC", now=now)
    assert client.get(url).json() == passed
    seed(sessions, "3", knowledge_point_id="different")
    assert client.get(url).json()["stage"] == "retest"
    seed(sessions, "2", correct_answer="A")
    assert client.get(url).json()["stage"] == "independent"


def test_incorrect_retry_returns_current_version_and_later_mistake_resets(bank):
    client, store, sessions = bank
    root = seed(sessions, "source", result="incorrect", user_answer="A")
    url = path(root)
    first = client.get(url).json()
    retry = client.post(url, json=submission(first, answer="A")).json()["progress"]
    assert retry == client.get(url).json()
    assert first["question"]["version"] != retry["question"]["version"]
    corrected = client.post(url, json=submission(retry)).json()["progress"]
    assert corrected["stage"] == "independent"
    store.review(root, "again", 2, "again", "A")
    assert client.get(url).json()["stage"] == "correction"


def test_old_review_and_freshness_constraints(bank):
    client, store, sessions = bank
    root = seed(sessions, "base", result="incorrect", user_answer="A")
    url = path(root)
    store.review(root, "manual", 0, "good", "B", self_report=True)
    assert client.get(url).json()["stage"] == "correction"
    store.review(root, "existing", 1, "good", "B")
    seed(sessions, "duplicate", question="question   BASE")
    seed(sessions, "prior-hint", hints_used=1)
    seed(sessions, "different", knowledge_point_id="velocity")
    seed(sessions, "wrong-material", material_id="another-textbook")
    seed(sessions, "tried", user_answer="A")
    seed(sessions, "subjective", question_type="essay")
    seed(sessions, "workspace", session="archived")
    seed(sessions, "other-kb", session="chemistry")
    seed(sessions, "other-space", session="separate")
    with store.connect() as db:
        db.execute("UPDATE sessions SET deleted_at=1 WHERE id='archived'")
        for session, workspace, kb in [
            ("mechanics", "here", "physics"),
            ("chemistry", "here", "chem"),
            ("separate", "there", "physics"),
        ]:
            db.execute(
                "UPDATE sessions SET preferences_json=? WHERE id=?",
                (json.dumps({"workspace_id": workspace, "knowledge_bases": [kb]}), session),
            )
    assert client.get(url).json()["reason"] == "no_fresh_question"
    fresh = seed(sessions, "fresh")
    progress = client.get(url).json()
    assert progress["question"]["id"] == fresh
    assert client.post(url, json=submission(progress, self_report=True)).status_code == 422
    seed(sessions, "fresh", correct_answer="A")
    assert client.post(url, json=submission(progress)).status_code == 409
    with store.connect() as db:
        db.execute("UPDATE sessions SET deleted_at=1 WHERE id='mechanics'")
    assert client.get(url).status_code == 404
    assert client.post(url, json=submission(progress)).status_code == 404


def test_tagged_imports_and_no_topic(bank):
    client, store, sessions = bank
    root = seed(sessions, "unlinked", knowledge_point_id="")
    store.review(root, "first", 0, "good", "B")
    assert client.get(path(root)).json()["reason"] == "no_topic"
    subjective = seed(sessions, "essay", question_type="essay")
    assert client.get(path(subjective)).json()["reason"] == "ungradable"
    for i, tag in enumerate(["概率", "极限", "概率"]):
        row = normalize_question({"题目": f"题目 {i}", "题型": "填空", "答案": "3", "标签": tag})
        store.commit_import(store.stage_import("test.csv", "mistakes" if i == 0 else "bank", [row]))
    with store.connect() as db:
        original, other, next_id = [
            row[0]
            for row in db.execute(
                "SELECT id FROM notebook_entries WHERE source='import' ORDER BY id"
            )
        ]
    url = path(original)
    progress = client.get(url).json()
    assert progress["topic"] == "概率"
    assert client.post(url, json=submission(progress, answer="unclear")).status_code == 422
    progress = client.post(url, json=submission(progress, answer="3")).json()["progress"]
    assert progress["question"]["id"] == next_id
    assert client.post(url, json=submission(progress, question_id=other)).status_code == 409
