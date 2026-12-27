from __future__ import annotations

from pathlib import Path

import pytest

from deeptutor.reading.catalog_store import ReadingCatalogStore
from deeptutor.reading.knowledge_capture import (
    mastery_source_records,
    organize_workspace_notes,
    send_workspace_to_notebook,
)
from deeptutor.reading.models import Annotation, OutlineEntry, ReadingError
from deeptutor.reading.store import ReadingStore
from deeptutor.services.notebook.service import NotebookManager


def test_notes_keep_quotes_locators_and_create_real_notebook_record(tmp_path: Path) -> None:
    reading, catalog, workspace_id, material_id = _workspace(tmp_path)
    notebook_manager = NotebookManager(base_dir=str(tmp_path / "notebooks"))
    notebook = notebook_manager.create_notebook("Research notes")

    notes = organize_workspace_notes(workspace_id, catalog=catalog, reading_store=reading)
    result = send_workspace_to_notebook(
        workspace_id,
        [notebook["id"]],
        catalog=catalog,
        reading_store=reading,
        notebook_manager=notebook_manager,
    )

    assert "> Evidence belongs here." in notes.markdown
    assert "locator 1" in notes.markdown
    assert result["record"]["type"] == "reading"
    stored = notebook_manager.get_notebook(notebook["id"])
    assert stored["records"][0]["metadata"]["reading_material_ids"] == [material_id]


def test_mastery_sources_are_bounded_and_material_labelled(tmp_path: Path) -> None:
    reading, catalog, workspace_id, material_id = _workspace(tmp_path)

    records = mastery_source_records(
        workspace_id,
        catalog=catalog,
        reading_store=reading,
        max_chars_per_material=500,
    )

    assert records[0]["id"] == material_id
    assert records[0]["title"] == "Grounded Paper"
    assert records[0]["output"].startswith("[section 1]")
    assert len(records[0]["output"]) <= 500


def _workspace(tmp_path: Path):
    root = tmp_path / "reading"
    reading = ReadingStore(root)
    catalog = ReadingCatalogStore(root)
    manifest = reading.ingest_units(
        "e" * 16,
        filename="grounded.md",
        title="Grounded Paper",
        units=["Evidence belongs here. " * 80],
    )
    catalog.register_manifest(manifest)
    workspace = catalog.create_workspace("Grounded Research", [manifest.material_id])
    reading.save_annotation(
        manifest.material_id,
        Annotation(
            annotation_id="",
            locator=1,
            kind="highlight",
            quote="Evidence belongs here.",
            note="Use this in the synthesis.",
        ),
    )
    return reading, catalog, workspace.workspace_id, manifest.material_id


def test_reading_planner_calibrates_printed_pages_and_keeps_late_lessons(tmp_path):
    reading = ReadingStore(tmp_path)
    catalog = ReadingCatalogStore(tmp_path)
    manifest = reading.ingest_units(
        "a" * 16,
        filename="lecture.pdf",
        title="Lectures",
        unit="page",
        outline=[OutlineEntry(1, "第 1–4 页"), OutlineEntry(5, "第 5–8 页")],
        units=[
            "[图片 1: cover.jpg]",
            "目录\n第1讲 函数 ....... 1\n第2讲 极限 ....... 3\n第3讲 导数 ....... 5",
            "[image 3: scan.png]",
            "1\nDefinition " * 100,
            "2\nExample",
            "3\nLimit theorem",
            "4\nExample",
            "5\nDerivative rules",
        ],
    )
    catalog.register_manifest(manifest)
    workspace = catalog.create_workspace("Plan", [manifest.material_id])
    records = mastery_source_records(
        workspace.workspace_id, catalog=catalog, reading_store=reading, max_chars_per_material=500
    )
    text = records[0]["output"]
    assert len(text) <= 500
    assert "[page 4] 第1讲 函数" in text and "Definition" in text
    assert "[page 6] 第2讲 极限" in text and "Limit theorem" in text
    assert "[page 8] 第3讲 导数" in text and "Derivative rules" in text
    assert "图片" not in text and "...." not in text


def test_unreadable_pages_are_reported_and_scope_is_checked(tmp_path):
    reading = ReadingStore(tmp_path)
    catalog = ReadingCatalogStore(tmp_path)
    for key, units in [
        ("a", ["[图片 1: a.jpg]", "Body"]),
        ("b", ["[图片 2: b.jpg]", "（图版或空白页，见原书）", "（本页 OCR 未识别出文字）"]),
    ]:
        manifest = reading.ingest_units(key * 16, filename=key + ".pdf", unit="page", units=units)
        catalog.register_manifest(manifest)
    workspace = catalog.create_workspace("Plan", ["a" * 16, "b" * 16])

    def records(key):
        return mastery_source_records(
            workspace.workspace_id, catalog=catalog, reading_store=reading, material_ids=[key * 16]
        )

    excerpt = records("a")[0]["output"]
    assert "No text sampled at page: 1" in excerpt and "[page 2] Body" in excerpt
    with pytest.raises(ReadingError, match="OCR"):
        records("b")
    with pytest.raises(ReadingError, match="does not belong"):
        records("c")


def test_evenly_spaced_fallback_fits_shared_budget(tmp_path):
    reading = ReadingStore(tmp_path)
    catalog = ReadingCatalogStore(tmp_path)
    ids = ["a" * 16, "b" * 16]
    for key in ids:
        manifest = reading.ingest_units(
            key, filename="slides.md", unit="slide", units=[f"Topic {n} " * 100 for n in range(80)]
        )
        catalog.register_manifest(manifest)
    workspace = catalog.create_workspace("Plan", ids)
    records = mastery_source_records(
        workspace.workspace_id,
        catalog=catalog,
        reading_store=reading,
        material_ids=[ids[1], ids[0], ids[1]],
        max_total_chars=801,
    )
    assert [record["id"] for record in records] == ids[::-1]
    for record in records:
        assert len(record["output"]) <= 400
        assert "[slide 1] Topic 0" in record["output"]
        assert "[slide 80] Topic 79" in record["output"]
