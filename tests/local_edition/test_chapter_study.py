"""Regression coverage for chapter selection, sampling and literal citations."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock

import pytest

from deeptutor.reading.chapter_study import chapter_scope, study_chapter
from deeptutor.reading.models import OutlineEntry, ReadingError
from deeptutor.reading.store import ReadingStore

_MATERIAL = "f" * 16
_LABELS = ["全景", "思想", "落地", "边界"]


def _book(tmp_path, units, outline=(), unit="page"):
    store = ReadingStore(tmp_path)
    store.ingest_units(_MATERIAL, filename="book.md", unit=unit, units=units, outline=outline)
    return store


def _sections():
    return [
        {
            "label": label,
            "kind": "补充" if label == "落地" else "推导",
            "source_id": 1,
            "explanation": f"结合本章说明{label}。",
        }
        for label in _LABELS
    ]


@pytest.fixture
def model(monkeypatch):
    mock = AsyncMock(return_value=json.dumps({"sections": _sections()}, ensure_ascii=False))
    monkeypatch.setattr("deeptutor.services.llm.complete", mock)
    return mock


def test_calibrated_toc_overrides_generated_groups(tmp_path):
    store = _book(
        tmp_path,
        [
            "封面",
            "目录\n第1讲 导数 ...... 1\n第2讲 泰勒公式 ...... 3",
            "1\n导函数",
            "2\n高阶导数",
            "3\n泰勒展开",
            "4\n余项",
        ],
        [OutlineEntry(1, "第 1–3 页"), OutlineEntry(4, "第 4–6 页")],
    )
    first = chapter_scope(store, _MATERIAL, 4)
    assert first["start"] == 3 and first["end"] == 4
    assert [(row["start"], row["end"]) for row in first["chapters"]] == [(1, 2), (3, 4), (5, 6)]
    assert chapter_scope(store, _MATERIAL, 5)["title"] == "第2讲 泰勒公式"
    with pytest.raises(ReadingError):
        chapter_scope(store, _MATERIAL, 7)


def test_chapter_inside_part_and_fourth_level_subsection(tmp_path):
    store = _book(
        tmp_path,
        ["正文"] * 6,
        [
            OutlineEntry(1, "第一部分 数学"),
            OutlineEntry(1, "第一章 数列", level=2),
            OutlineEntry(2, "小节", level=4),
            OutlineEntry(4, "第二章 极限", level=2),
        ],
    )
    scope = chapter_scope(store, _MATERIAL, 2)
    assert (scope["title"], scope["start"], scope["end"]) == ("第一章 数列", 1, 3)
    assert chapter_scope(store, _MATERIAL, 6)["title"] == "第二章 极限"


def test_synthetic_groups_and_native_chapters(tmp_path):
    store = _book(tmp_path, ["正文"] * 43)
    last = chapter_scope(store, _MATERIAL, 43)
    assert (last["start"], last["end"]) == (41, 43)
    store = _book(tmp_path / "other", ["引言", "内容", "结论"], unit="chapter")
    middle = chapter_scope(store, _MATERIAL, 2)
    assert (middle["start"], middle["end"], middle["unit"]) == (2, 2, "chapter")


def test_existing_page_groups_remain_navigable_without_printed_toc(tmp_path):
    store = _book(
        tmp_path,
        ["教材正文"] * 6,
        [OutlineEntry(1, "第 1–3 页"), OutlineEntry(4, "第 4–6 页")],
    )
    scope = chapter_scope(store, _MATERIAL, 4)
    assert (scope["title"], scope["start"], scope["end"]) == ("第 4–6 页", 4, 6)


@pytest.mark.asyncio
async def test_grounding_preserves_source_and_excludes_other_chapters(tmp_path, model):
    text = "热量沿温度梯度的反方向\n 传递。"
    store = _book(
        tmp_path,
        ["前一章", text, "[image 1: foo.png]", "导热系数表示物体的导热能力。", "后一章"],
        [OutlineEntry(1, "第一章"), OutlineEntry(2, "第二章"), OutlineEntry(5, "第三章")],
    )
    sections = _sections()
    sections[0].update(source_id=None, locator=2, quote="热量沿温度梯度的反方向 传递。")
    sections[1]["source_id"] = 2
    model.return_value = json.dumps({"sections": sections[::-1]})
    result = await study_chapter(store, _MATERIAL, 3)
    assert [row["label"] for row in result["sections"]] == _LABELS
    assert result["sections"][0]["quote"] == text
    assert result["sections"][1]["locator"] == 4
    assert result["sections"][2]["kind"] == "补充"
    for item in result["sections"]:
        assert item["quote"] in store.unit_text(_MATERIAL, item["locator"])
    assert result["sampled"] == [2, 4] and result["gaps"] == [3]
    prompt = model.await_args.kwargs["prompt"]
    assert "前一章" not in prompt and "后一章" not in prompt and "foo.png" not in prompt


@pytest.mark.asyncio
async def test_limits_include_current_page_and_mark_partial_sources(tmp_path, model, monkeypatch):
    from deeptutor.config.settings import limits

    monkeypatch.setattr(limits.topic_generation, "max_sources", 3)
    monkeypatch.setattr(limits.topic_generation, "max_source_excerpt", 400)
    monkeypatch.setattr(limits.topic_generation, "max_source_total", 900)
    store = _book(tmp_path, [f"内容 {n}" * 500 for n in range(20)])
    result = await study_chapter(store, _MATERIAL, 19)
    assert result["sampled"] == [1, 19, 20]
    assert result["partial"] == result["sampled"]
    sources = json.loads(model.await_args.kwargs["prompt"])["sources"]
    assert sum(len(source["text"]) for source in sources) <= 900
    assert {source["locator"] for source in sources} == set(result["sampled"])


@pytest.mark.asyncio
async def test_partly_scanned_page_keeps_quotes_separate(tmp_path, model):
    store = _book(
        tmp_path, ["导热公式见图\n[图片 1: x.jpg]\n适用于稳态情形"], [OutlineEntry(1, "第一章")]
    )
    result = await study_chapter(store, _MATERIAL, 1)
    assert result["title"] == "第一章" and result["partial"] == [1]
    assert result["sections"][0]["quote"] == "导热公式见图"
    assert "x.jpg" not in model.await_args.kwargs["prompt"]


@pytest.mark.asyncio
async def test_revised_material_during_generation_is_rejected(tmp_path, model):
    store = _book(tmp_path, ["原文相同，资料修订。"])

    def revise(**kwargs):
        store.ingest_units(
            _MATERIAL, filename="revised.md", units=["原文相同，资料修订。", "新章节"]
        )
        return json.dumps({"sections": _sections()})

    model.side_effect = revise
    with pytest.raises(ReadingError, match="已变化"):
        await study_chapter(store, _MATERIAL, 1)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad",
    [
        {"source_id": 99},
        {"source_id": True},
        {"locator": 2},
        {"quote": "降温时热量变化为 +10 焦耳"},
        {"source_id": None, "locator": 1},
        {"kind": "原文"},
        {"explanation": "  "},
        {"label": "边界"},
    ],
)
async def test_invalid_sections_and_forged_citations_are_rejected(tmp_path, model, bad):
    store = _book(tmp_path, ["降温时热量变化为 -10 焦耳"])
    sections = _sections()
    sections[0].update(bad)
    model.return_value = json.dumps({"sections": sections})
    with pytest.raises(ReadingError):
        await study_chapter(store, _MATERIAL, 1)


@pytest.mark.asyncio
async def test_missing_text_never_reaches_model(tmp_path, model):
    store = _book(
        tmp_path,
        [
            "目录\n第一章 ...... 1",
            "2\n[图片 1: x.jpg]",
            "（图版或空白页，见原书）",
            "（本页 OCR 未识别出文字）",
        ],
    )
    with pytest.raises(ReadingError, match="OCR"):
        await study_chapter(store, _MATERIAL, 3)
    model.assert_not_awaited()


@pytest.mark.asyncio
async def test_partial_sections_retry_once_and_verify_array_response(tmp_path, model):
    store = _book(tmp_path, ["平壁的温度沿厚度变化。"])
    model.side_effect = [json.dumps({"sections": _sections()[:1]}), json.dumps(_sections())]
    result = await study_chapter(store, _MATERIAL, 1)
    assert [row["label"] for row in result["sections"]] == _LABELS
    assert model.await_count == 2


@pytest.mark.asyncio
async def test_malformed_model_or_request_failure_is_reported(tmp_path, model):
    store = _book(tmp_path, ["正文可用"])
    model.return_value = "{}"
    with pytest.raises(ReadingError, match="四项"):
        await study_chapter(store, _MATERIAL, 1)
    assert model.await_count == 2
    model.side_effect = RuntimeError("service unavailable")
    with pytest.raises(ReadingError, match="模型调用失败"):
        await study_chapter(store, _MATERIAL, 1)
