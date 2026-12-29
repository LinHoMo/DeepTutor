#!/usr/bin/env python3
"""Validate chapter briefs (`briefs/<chapter>.json`) without touching the 1.1 asset contract."""

from __future__ import annotations

import json
import re
import sys
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.schema import enum  # noqa: E402
from lib.blocks import build_markers, ref_exists  # noqa: E402  标记解析在 lib，不再反向 import core
from lib.source_registry import source_content_paths  # noqa: E402

BRIEF_SCHEMA_PATH = Path(__file__).resolve().parents[3] / "references" / "chapter-brief-schema.json"


@lru_cache(maxsize=2)
def brief_schema() -> Dict[str, Any]:
    return json.loads(BRIEF_SCHEMA_PATH.read_text(encoding="utf-8"))


def pattern(name: str) -> re.Pattern[str]:
    return re.compile(brief_schema()["patterns"][name])


def enum_for(field: str) -> List[str]:
    return list(enum(brief_schema()["enum_map"][field]))


def _object(container: Dict[str, Any], key: str, path: str, errors: List[str]) -> Dict[str, Any]:
    value = container.get(key)
    if not isinstance(value, dict):
        errors.append(f"{path}.{key} must be an object, got {type(value).__name__}")
        return {}
    return value


def _array(container: Dict[str, Any], key: str, path: str, errors: List[str]) -> List[Any]:
    value = container.get(key)
    if not isinstance(value, list):
        errors.append(f"{path}.{key} must be an array, got {type(value).__name__}")
        return []
    return value


def _nonempty_string(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _require_string_array(container: Dict[str, Any], key: str, path: str, errors: List[str], allow_empty: bool = True) -> List[str]:
    values = _array(container, key, path, errors)
    for index, value in enumerate(values):
        if not _nonempty_string(value):
            errors.append(f"{path}.{key}[{index}] must be a non-empty string")
    if not allow_empty and not values:
        errors.append(f"{path}.{key} must not be empty")
    return [value for value in values if isinstance(value, str)]


def _require_keys(container: Dict[str, Any], keys: List[str], path: str, errors: List[str]) -> None:
    for key in keys:
        if key not in container:
            errors.append(f"{path} is missing required key: {key}")


def _check_refs(refs: List[str], path: str, source_id: str, chapter_id: str, markers: Optional[Any], errors: List[str]) -> None:
    ref_pattern = pattern("source_ref")
    for index, ref in enumerate(refs):
        if not ref_pattern.match(ref):
            errors.append(f"{path}[{index}] has invalid source reference")
            continue
        if not ref.startswith(source_id + "#"):
            errors.append(f"{path}[{index}] references a different source: {ref}")
            continue
        if markers is not None and not ref_exists(ref, markers):
            errors.append(f"{path}[{index}] does not exist in extracted text: {ref}")
        if not (
            ref.startswith(chapter_id + "-")
            or ref.startswith(source_id + "#p.")
            or ref.startswith(source_id + "#section:")
        ):
            errors.append(f"{path}[{index}] is outside chapter {chapter_id}: {ref}")


def _chapter_paragraph_count(markers: Any, chapter_id: str) -> int:
    return sum(1 for marker in markers[0] if marker.startswith(chapter_id + "-"))


def load_markers(results_dir: Path) -> Dict[str, Any]:
    cache: Dict[str, Any] = {}
    for source_id, content in source_content_paths(results_dir).items():
        cache[source_id] = build_markers(content.read_text(encoding="utf-8"))
    return cache


def validate_brief(data: Any, results_dir: Optional[Path] = None) -> List[str]:
    errors: List[str] = []
    if not isinstance(data, dict):
        return ["Root JSON value must be an object"]

    _require_keys(data, brief_schema()["required_keys"]["root"], "$", errors)
    if data.get("schema_version") not in set(brief_schema()["accepted_schema_versions"]):
        errors.append(f"$.schema_version must be one of {brief_schema()['accepted_schema_versions']}")

    chapter_id = data.get("chapter_id")
    source_id = data.get("source_id")
    if not isinstance(chapter_id, str) or not pattern("chapter_id").match(chapter_id):
        errors.append("$.chapter_id must match Sxxx#Cxxx")
    if not isinstance(source_id, str) or not re.match(r"^S\d{3}$", source_id):
        errors.append("$.source_id must match Sxxx")
    elif isinstance(chapter_id, str) and chapter_id and not chapter_id.startswith(source_id + "#"):
        errors.append("$.source_id must match the prefix of chapter_id")
    if not _nonempty_string(data.get("title")):
        errors.append("$.title must be a non-empty string")
    _require_string_array(data, "section_path", "$", errors, allow_empty=False)
    if data.get("status") not in enum_for("status"):
        errors.append(f"$.status must be one of {enum_for('status')}")

    coverage = _object(data, "coverage", "$", errors)
    if coverage:
        _require_keys(coverage, brief_schema()["required_keys"]["coverage"], "$.coverage", errors)
        total = coverage.get("paragraphs_total")
        covered = coverage.get("paragraphs_covered")
        if not isinstance(total, int) or isinstance(total, bool) or total < 0:
            errors.append("$.coverage.paragraphs_total must be a non-negative integer")
        if not isinstance(covered, int) or isinstance(covered, bool) or covered < 0:
            errors.append("$.coverage.paragraphs_covered must be a non-negative integer")
        if isinstance(total, int) and isinstance(covered, int) and covered > total:
            errors.append("$.coverage.paragraphs_covered cannot exceed paragraphs_total")
        if not isinstance(coverage.get("complete"), bool):
            errors.append("$.coverage.complete must be a boolean")
        paragraph_refs = _require_string_array(coverage, "paragraph_refs", "$.coverage", errors)
        _check_refs(paragraph_refs, "$.coverage.paragraph_refs", source_id or "", chapter_id or "", None, errors)
        if data.get("status") == "complete" and not (coverage.get("complete") is True and total == covered):
            errors.append("$.coverage must be complete and fully covered when status=complete")

    themes = _array(data, "themes", "$", errors)
    for index, theme in enumerate(themes):
        path = f"$.themes[{index}]"
        if not isinstance(theme, dict):
            errors.append(f"{path} must be an object")
            continue
        _require_keys(theme, brief_schema()["required_keys"]["themes[]"], path, errors)
        if not _nonempty_string(theme.get("theme")):
            errors.append(f"{path}.theme must be a non-empty string")
        if not _nonempty_string(theme.get("summary")):
            errors.append(f"{path}.summary must be a non-empty string")
        _require_string_array(theme, "claim_ids", path, errors, allow_empty=False)

    claims = _array(data, "claims", "$", errors)
    claim_ids = set()
    for index, claim in enumerate(claims):
        path = f"$.claims[{index}]"
        if not isinstance(claim, dict):
            errors.append(f"{path} must be an object")
            continue
        _require_keys(claim, brief_schema()["required_keys"]["claims[]"], path, errors)
        claim_id = claim.get("claim_id")
        if not isinstance(claim_id, str) or not pattern("claim_id").match(claim_id):
            errors.append(f"{path}.claim_id must match Sxxx-Axx")
        elif claim_id in claim_ids:
            errors.append(f"{path}.claim_id is duplicated: {claim_id}")
        else:
            claim_ids.add(claim_id)
        for field in ("claim", "evidence"):
            if not _nonempty_string(claim.get(field)):
                errors.append(f"{path}.{field} must be a non-empty string")
        if claim.get("evidence_type") not in enum_for("evidence_type"):
            errors.append(f"{path}.evidence_type must be one of {enum_for('evidence_type')}")
        if claim.get("confidence") not in enum_for("confidence"):
            errors.append(f"{path}.confidence must be one of {enum_for('confidence')}")
        refs = _require_string_array(claim, "source_refs", path, errors, allow_empty=False)
        _check_refs(refs, f"{path}.source_refs", source_id or "", chapter_id or "", None, errors)
        counters = _array(claim, "counter_evidence", path, errors)
        for c_index, counter in enumerate(counters):
            c_path = f"{path}.counter_evidence[{c_index}]"
            if not isinstance(counter, dict):
                errors.append(f"{c_path} must be an object")
                continue
            _require_keys(counter, brief_schema()["required_keys"]["counter_evidence[]"], c_path, errors)
            if not _nonempty_string(counter.get("claim")):
                errors.append(f"{c_path}.claim must be a non-empty string")
            c_refs = _require_string_array(counter, "source_refs", c_path, errors, allow_empty=False)
            _check_refs(c_refs, f"{c_path}.source_refs", source_id or "", chapter_id or "", None, errors)

    for index, theme in enumerate(themes):
        if isinstance(theme, dict):
            for claim_id in theme.get("claim_ids", []):
                if isinstance(claim_id, str) and claim_id not in claim_ids:
                    errors.append(f"$.themes[{index}].claim_ids references unknown claim: {claim_id}")

    actions = _array(data, "actions", "$", errors)
    for index, action in enumerate(actions):
        path = f"$.actions[{index}]"
        if not isinstance(action, dict):
            errors.append(f"{path} must be an object")
            continue
        _require_keys(action, brief_schema()["required_keys"]["actions[]"], path, errors)
        if not isinstance(action.get("step"), int) or isinstance(action.get("step"), bool):
            errors.append(f"{path}.step must be an integer")
        if not _nonempty_string(action.get("action")):
            errors.append(f"{path}.action must be a non-empty string")
        if action.get("basis") not in enum_for("action_basis"):
            errors.append(f"{path}.basis must be one of {enum_for('action_basis')}")
        _require_string_array(action, "prerequisites", path, errors)
        _require_string_array(action, "notes", path, errors)
        refs = _require_string_array(action, "source_refs", path, errors, allow_empty=False)
        _check_refs(refs, f"{path}.source_refs", source_id or "", chapter_id or "", None, errors)

    boundaries = _array(data, "boundaries", "$", errors)
    for index, boundary in enumerate(boundaries):
        path = f"$.boundaries[{index}]"
        if not isinstance(boundary, dict):
            errors.append(f"{path} must be an object")
            continue
        _require_keys(boundary, brief_schema()["required_keys"]["boundaries[]"], path, errors)
        if not _nonempty_string(boundary.get("issue")):
            errors.append(f"{path}.issue must be a non-empty string")
        if boundary.get("type") not in enum_for("boundary_type"):
            errors.append(f"{path}.type must be one of {enum_for('boundary_type')}")
        refs = _require_string_array(boundary, "source_refs", path, errors, allow_empty=False)
        _check_refs(refs, f"{path}.source_refs", source_id or "", chapter_id or "", None, errors)

    questions = _array(data, "open_questions", "$", errors)
    for index, question in enumerate(questions):
        path = f"$.open_questions[{index}]"
        if not isinstance(question, dict):
            errors.append(f"{path} must be an object")
            continue
        _require_keys(question, brief_schema()["required_keys"]["open_questions[]"], path, errors)
        for field in ("question", "reason"):
            if not _nonempty_string(question.get(field)):
                errors.append(f"{path}.{field} must be a non-empty string")

    if results_dir is not None:
        markers = load_markers(Path(results_dir))
        if source_id not in markers:
            errors.append(f"results-dir has no extracted text for {source_id}")
        else:
            actual_total = _chapter_paragraph_count(markers[source_id], str(chapter_id))
            if actual_total == 0:
                errors.append(f"{chapter_id} has no paragraph markers in extracted text")
            elif coverage.get("paragraphs_total") != actual_total:
                errors.append(
                    f"$.coverage.paragraphs_total={coverage.get('paragraphs_total')} but extracted text has {actual_total} paragraphs"
                )
            _check_refs_for_results(data, source_id, markers[source_id], errors)

    return errors


def _iter_refs(value: Any, path: str = "$"):
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = f"{path}.{key}"
            if key in ("source_refs", "basis_refs", "paragraph_refs") and isinstance(child, list):
                for index, ref in enumerate(child):
                    if isinstance(ref, str):
                        yield f"{child_path}[{index}]", ref
            else:
                yield from _iter_refs(child, child_path)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _iter_refs(child, f"{path}[{index}]")


def _check_refs_for_results(data: Any, source_id: str, markers: Any, errors: List[str]) -> None:
    for path, ref in _iter_refs(data):
        if not ref.startswith(source_id + "#"):
            continue
        if not ref_exists(ref, markers):
            errors.append(f"{path} does not exist in extracted text: {ref}")
