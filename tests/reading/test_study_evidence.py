from __future__ import annotations

import pytest

from deeptutor.reading.models import Annotation, ReadingError
from deeptutor.reading.store import ReadingStore
from deeptutor.reading.study_evidence import study_evidence


def _book(tmp_path, *pages):
    store = ReadingStore(tmp_path)
    manifest = store.ingest_units("a" * 16, filename="lecture.pdf", units=pages, unit="page")
    return store, manifest.material_id


def test_local_and_cross_chapter_definitions_have_literal_page_quotes(tmp_path):
    store, mid = _book(
        tmp_path,
        "λ 表示波长。去年考过波动问题。",
        r"$\lambda$ 表示导热系数。传热学的热导率记为 λ。",
        "λ 的单位是什么？在这个式子中代入 λ。",
        "F 一一工作机的工作阻力，N；p 表示压强。",
        "λ 表示特征值。Λ 表示集合。λ₁ 为第一特征值。",
    )
    local = study_evidence(store, mid, 3, start=2, end=4)
    assert {x["label"] for x in local["definitions"]} == {"λ", "F", "p"}
    assert [x["locator"] for x in local["definitions"]] == [2, 2, 4, 4]
    for symbol in ("λ", r"\lambda", r"$\lambda$", r"\(\lambda\)"):
        result = study_evidence(store, mid, 3, start=2, end=4, symbol=symbol)
        assert not result["signals"] and not result["truncated"]
        assert [x["locator"] for x in result["definitions"]] == [2, 2, 1, 5]
        for item in result["definitions"]:
            assert item["label"] == "λ" and item["source"] == "material"
            assert item["quote"] in store.unit_text(mid, item["locator"])


def test_subscript_english_and_case_sensitive_lookup(tmp_path):
    store, mid = _book(
        tmp_path,
        r"$q_{1}$ represents total flux. Q_1 表示热量。",
        "q₁ denotes the first component. q_12 is the heat flux. F is the applied force.",
        r"比热容记为 $c_p$。$\alpha_{1}$ 表示入射角。",
    )
    items = study_evidence(store, mid, 2, start=2, end=2, symbol="q_1")["definitions"]
    assert [x["locator"] for x in items] == [2, 1]
    assert all(x["label"] == "q_1" for x in items)
    all_items = study_evidence(store, mid, 2, start=1, end=3)["definitions"]
    assert {x["label"] for x in all_items} == {"q_1", "Q_1", "F", "q_12", "c_p", "α_1"}


def test_signals_separate_history_and_uncertainty_from_commitments(tmp_path):
    store, mid = _book(
        tmp_path,
        "老师说积分去年考过，今年不一定考。老师特别强调极限的条件。",
        "本学期明确不考第一节。只复习第二节，线性代数必考。",
        "近十年未考过。这个例子会考吗？不考虑阻力。是否会考尚不清楚。",
        "老师说不一定会考。This will not be on the exam.",
        "[图片 3: 今年必考。P 表示功率。]（本页 OCR 未识别出文字）",
        "本题主要考查极限运算。常要考生练习。可能是考生认为。并非考点。思考过程。",
        "老师并非说每年必考。Theorem A will be on the exam. B might be on the exam.",
    )
    result = study_evidence(store, mid, 1, start=1, end=7)
    assert not result["definitions"]
    assert [r["label"] for r in result["signals"]] == [
        "往年考过",
        "可能考",
        "仅强调",
        "明确不考",
        "明确考",
        "可能考",
        "明确不考",
        "可能考",
        "明确考",
        "可能考",
    ]
    for row in result["signals"]:
        assert row["source"] == "material"
        assert row["quote"] in store.unit_text(mid, row["locator"])


def test_annotations_are_personal_evidence_not_fabricated_page_quotes(tmp_path):
    store, mid = _book(tmp_path, "本讲介绍傅里叶定律。", "作业要求。")
    mark = Annotation(annotation_id="", locator=1, quote="傅里叶定律", note="老师说这道题必考。")
    saved = store.save_annotation(mid, mark)
    store.save_annotation(mid, mark.touched(author="model"))
    store.save_annotation(mid, mark.touched(resolution="ambiguous"))
    store.save_annotation(mid, mark.touched(quote="这句不在材料中"))
    store.save_annotation(mid, mark.touched(quote="", locator=2, note="去年考过。"))
    result = study_evidence(store, mid, 1, start=1, end=1)
    assert result["signals"] == [
        {
            "label": "明确考",
            "locator": 1,
            "quote": mark.quote,
            "note": mark.note,
            "source": "annotation",
            "annotation_id": saved.annotation_id,
        }
    ]
    page_note = study_evidence(store, mid, 2, start=2, end=2)["signals"][0]
    assert page_note["quote"] == "" and page_note["note"] == "去年考过。"


def test_bounds_truncation_and_material_isolation(tmp_path):
    store, mid = _book(tmp_path, "（图版或空白页，见原书）", "x 为未知数。" * 20)
    store.ingest_units("b" * 16, filename="other.pdf", units=["F 表示力矩。必考。"])
    result = study_evidence(store, mid, 2, start=1, end=2, symbol="F")
    assert result == {"definitions": [], "signals": [], "truncated": False}
    assert len(study_evidence(store, mid, 2, start=1, end=2)["definitions"]) == 1
    for start, page, end in [(0, 1, 1), (1, 1, 3), (2, 1, 2)]:
        with pytest.raises(ReadingError):
            study_evidence(store, mid, page, start=start, end=end)
    for invalid in (".*", "[", "x" * 49):
        with pytest.raises(ReadingError):
            study_evidence(store, mid, 1, start=1, end=1, symbol=invalid)
    other, mid = _book(tmp_path / "second", *(f"x 表示变量{i}。" for i in range(18)))
    result = study_evidence(other, mid, 14, start=14, end=14, symbol="x")
    assert result["truncated"] and len(result["definitions"]) == 12
    assert result["definitions"][0]["locator"] == 14


def test_short_annotations_keep_their_anchor_and_past_patterns_stay_historical(tmp_path):
    store, mid = _book(tmp_path, "F 表示力。往年每年必考。老师没明确说必考。")
    store.save_annotation(
        mid, Annotation(annotation_id="", locator=1, quote="F 表示力", note="不考")
    )
    result = study_evidence(store, mid, 1, start=1, end=1)
    assert [row["label"] for row in result["definitions"]] == ["F"]
    assert [row["label"] for row in result["signals"]] == ["明确不考", "往年考过"]
