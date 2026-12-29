"""Chapter studies must stay grounded, scoped, and available after failed retries."""

import json
from unittest.mock import AsyncMock

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.api.routers import reading
from deeptutor.multi_user import learning_access
from deeptutor.reading import ReadingCatalogStore, ReadingStore
from deeptutor.reading.chapter_study import _study_path
from deeptutor.reading.models import OutlineEntry

_MATERIAL = "a" * 16
_LABELS = ["全景", "思想", "落地", "边界"]
_UNITS = [
    "λ 表示墙体的导热系数。老师强调稳态边界条件。",
    "平壁内的温度沿厚度方向线性变化。",
    "[图片 1: diagram.png]",
    "λ 表示波长。往年考过波长与频率的关系。",
]


def _path(locator=1, material_id=_MATERIAL):
    return f"/api/reading/materials/{material_id}/chapter-study?locator={locator}"


def _load_book(store):
    return store.ingest_units(
        _MATERIAL,
        filename="lesson.md",
        unit="page",
        units=_UNITS,
        outline=[OutlineEntry(1, "第一章 导热"), OutlineEntry(4, "第二章 波动")],
    )


def _answer():
    return {
        "sections": [
            {
                "label": label,
                "source_id": 1,
                "kind": "补充" if label == "落地" else "推导",
                "explanation": f"本节的{label}讲解",
            }
            for label in _LABELS
        ]
    }


@pytest.fixture
def chapter(tmp_path, monkeypatch):
    store = ReadingStore(tmp_path / "reading")
    _load_book(store)
    model = AsyncMock(return_value=json.dumps(_answer()))
    monkeypatch.setattr("deeptutor.services.llm.complete", model)
    monkeypatch.setattr(reading, "_store", lambda: store)
    policy = {"reading": {"material_ids": ["*"], "extensions": ["guided_learning"]}}
    monkeypatch.setattr(learning_access, "current_learning_policy", lambda: policy)
    app = FastAPI()
    app.include_router(reading.router, prefix="/api/reading")
    with TestClient(app) as client:
        yield client, store, model, policy["reading"]


def test_chapter_get_shows_local_evidence_and_scopes_symbol_search(chapter):
    client, _, model, _ = chapter
    response = client.get(_path(2))
    assert response.status_code == 200
    current = response.json()
    assert (current["start"], current["end"]) == (1, 3)
    assert current["study"] is None
    assert [item["locator"] for item in current["definitions"]] == [1]
    assert [item["label"] for item in current["signals"]] == ["仅强调"]
    matching = client.get(_path(2) + "&symbol=λ").json()
    assert [item["locator"] for item in matching["definitions"]] == [1, 4]
    assert matching["signals"] == current["signals"]
    model.assert_not_awaited()


def test_post_is_saved_and_reopened_on_another_page_of_the_same_chapter(chapter, monkeypatch):
    client, store, model, _ = chapter
    response = client.post(_path(2))
    assert response.status_code == 200
    study = response.json()
    assert study["sampled"] == [1, 2] and study["gaps"] == [3]
    assert [row["label"] for row in study["sections"]] == _LABELS
    for row in study["sections"]:
        assert row["quote"] in _UNITS[row["locator"] - 1]
    prompt = json.loads(model.await_args.kwargs["prompt"])
    assert [src["locator"] for src in prompt["sources"]] == [1, 2]
    monkeypatch.setattr(reading, "_store", lambda: ReadingStore(store.root))
    assert client.get(_path(1)).json()["study"] == study
    assert client.get(_path(3)).json()["study"] == study
    assert client.get(_path(4)).json()["study"] is None
    model.assert_awaited_once()
    assert client.post(_path(4)).json()["start"] == 4
    assert client.get(_path(2)).json()["study"] == study


def test_cache_isolated_for_shared_content_and_other_workspaces(chapter, monkeypatch, tmp_path):
    client, store, _, _ = chapter
    alias = "rm_" + "b" * 12
    ReadingCatalogStore(store.root).upsert_material(
        material_id=alias,
        content_id=_MATERIAL,
        filename="lesson.md",
        title="Alias",
        source_kind="file",
        status="ready",
    )
    assert store.unit_text(alias, 1) == _UNITS[0]
    study = client.post(_path()).json()
    assert client.get(_path(material_id=alias)).json()["study"] is None
    other = ReadingStore(tmp_path / "other")
    _load_book(other)
    monkeypatch.setattr(reading, "_store", lambda: other)
    assert client.get(_path()).json()["study"] is None
    monkeypatch.setattr(reading, "_store", lambda: store)
    assert client.get(_path()).json()["study"] == study


@pytest.mark.parametrize("change", ["revision", "citation", "uncited", "gap"])
def test_replaced_material_or_corrected_pages_cannot_reuse_study(chapter, change):
    client, store, model, _ = chapter
    study = client.post(_path()).json()
    assert client.get(_path()).json()["study"] == study
    if change == "revision":
        assert _load_book(store).revision > study["revision"]
    else:
        # Simulate a page OCR correction with unchanged chapter offsets and revision.
        page = {"citation": 1, "uncited": 2, "gap": 3}[change]
        store._unit_file(store.root / _MATERIAL, page).write_text("校正后的内容", encoding="utf8")
    assert client.get(_path()).json()["study"] is None
    model.assert_awaited_once()


@pytest.mark.parametrize(
    "patch",
    [
        {"sampled": "bad"},
        {"sampled": [True, 2]},
        {"sampled": [1, 1, 2]},
        {"sampled": [2]},
        {"gaps": [1, 3]},
        {"gaps": [4]},
        {"partial": [3]},
        {"partial": [1]},
        {"unit": "chapter"},
        {"revision": True},
        {"sections": None},
    ],
)
def test_invalid_coverage_or_metadata_is_a_cache_miss(chapter, patch):
    client, store, model, _ = chapter
    study = client.post(_path()).json()
    path = _study_path(store, _MATERIAL, study)
    path.write_text(json.dumps({**study, **patch}), encoding="utf8")
    assert client.get(_path(2)).json()["study"] is None
    model.assert_awaited_once()


@pytest.mark.parametrize(
    "patch",
    [
        {"quote": ""},
        {"quote": f"  {_UNITS[0]}"},
        {"locator": True},
        {"label": "边界"},
        {"explanation": "  "},
        {"kind": "原文"},
        {"kind": None, "explanation": None},
    ],
)
def test_damaged_section_is_hidden_and_can_be_regenerated(chapter, patch):
    client, store, _, _ = chapter
    study = client.post(_path()).json()
    path = _study_path(store, _MATERIAL, study)
    for key, value in patch.items():
        if value is None:
            del study["sections"][0][key]
        else:
            study["sections"][0][key] = value
    path.write_text(json.dumps(study), encoding="utf8")
    assert client.get(_path(2)).json()["study"] is None
    assert client.post(_path()).status_code == 200
    assert client.get(_path(2)).json()["study"]["sections"][0]["quote"] == _UNITS[0]


def test_unreadable_cache_still_allows_chapter_navigation(chapter):
    client, store, _, _ = chapter
    study = client.post(_path()).json()
    _study_path(store, _MATERIAL, study).write_bytes(b"\xff")
    response = client.get(_path())
    assert response.status_code == 200
    assert response.json()["study"] is None
    assert response.json()["definitions"][0]["locator"] == 1


def test_ocr_change_during_generation_blocks_stale_save(chapter):
    client, store, model, _ = chapter

    def correct_page(**kwargs):
        store._unit_file(store.root / _MATERIAL, 2).write_text("校正后的内容", encoding="utf8")
        return json.dumps(_answer())

    model.side_effect = correct_page
    assert client.post(_path()).status_code == 400
    assert client.get(_path()).json()["study"] is None


@pytest.mark.parametrize("permission", ["material_ids", "extensions"])
def test_denied_access_hides_saved_studies_and_blocks_generation(chapter, permission):
    client, _, model, policy = chapter
    assert client.post(_path()).status_code == 200
    policy[permission] = []
    assert client.get(_path()).status_code == 403
    assert client.post(_path()).status_code == 403
    model.assert_awaited_once()


def test_revocation_during_generation_blocks_save(chapter):
    client, _, model, policy = chapter

    def revoke(**kwargs):
        policy["extensions"] = []
        return json.dumps(_answer())

    model.side_effect = revoke
    assert client.post(_path()).status_code == 403
    policy["extensions"] = ["guided_learning"]
    assert client.get(_path()).json()["study"] is None


def test_failed_regeneration_preserves_previous_verified_result(chapter):
    client, _, model, _ = chapter
    study = client.post(_path()).json()
    bad = _answer()
    bad["sections"][0]["quote"] = "不存在的原文"
    model.return_value = json.dumps(bad)
    assert client.post(_path()).status_code == 400
    assert client.get(_path(2)).json()["study"] == study
    model.side_effect = RuntimeError("upstream failure")
    failed = client.post(_path())
    assert failed.status_code == 400 and "upstream failure" not in failed.text
    assert client.get(_path(2)).json()["study"] == study
    model.side_effect = None
    revised = _answer()
    revised["sections"][0]["explanation"] = "再次精读"
    model.return_value = json.dumps(revised)
    assert client.post(_path()).status_code == 200
    assert client.get(_path(2)).json()["study"]["sections"][0]["explanation"] == "再次精读"


def test_invalid_parameters_stop_before_generation(chapter):
    client, _, model, _ = chapter
    assert client.get(_path() + "&symbol=not-a-symbol").status_code == 400
    assert client.get(_path() + "&symbol=" + "x" * 49).status_code == 422
    for method in (client.get, client.post):
        assert method(_path(0)).status_code == 422
        assert method(_path(5)).status_code == 400
        assert method(_path(material_id="b" * 16)).status_code == 404
    model.assert_not_awaited()
