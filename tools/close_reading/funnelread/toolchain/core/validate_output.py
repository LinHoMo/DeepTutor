#!/usr/bin/env python3
"""Validate FunnelRead JSON output against references/output-schema.json (stdlib only)."""

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.schema import accepted_versions, enum, pattern, required_keys  # noqa: E402

# 契约取值全部来自 references/output-schema.json：此处只允许引用，不允许重复字面量
SOURCE_ID_PATTERN = pattern("source_id")
ARGUMENT_ID_PATTERN = pattern("argument_id")
SOURCE_REF_PATTERN = pattern("source_ref")
ACCEPTED_SCHEMA_VERSIONS = accepted_versions()
STATUSES = set(enum("extraction_status"))
TEXT_TYPES = set(enum("text_type"))
BASES = set(enum("action_basis"))
LIMITATION_TYPES = set(enum("limitation_type"))
RELATIONSHIP_TYPES = set(enum("relationship_type"))
CONFIDENCES = set(enum("confidence"))
EVIDENCE_TYPES = set(enum("evidence_type"))
CONSENSUS_INDEPENDENCE = set(enum("consensus_independence"))
COVERAGE_SCOPES = set(enum("coverage_scope"))
READING_MODES = set(enum("reading_mode"))
CHAPTER_DISPOSITION_STATUSES = set(enum("chapter_disposition_status"))
STATEMENT_TYPES = set(enum("statement_type"))
VERIFIABILITY = set(enum("verifiability"))
READER_STATUSES = set(enum("reader_status"))


def _type_name(value):
    return type(value).__name__


def require_object(container, key, path, errors):
    value = container.get(key)
    if not isinstance(value, dict):
        errors.append(f"{path}.{key} must be an object, got {_type_name(value)}")
        return {}
    return value


def require_array(container, key, path, errors):
    value = container.get(key)
    if not isinstance(value, list):
        errors.append(f"{path}.{key} must be an array, got {_type_name(value)}")
        return []
    return value


def require_string_array(container, key, path, errors, allow_empty=True):
    value = require_array(container, key, path, errors)
    item_path = f"{path}.{key}"
    for index, item in enumerate(value):
        if not isinstance(item, str) or not item.strip():
            errors.append(f"{item_path}[{index}] must be a non-empty string")
    if not allow_empty and not value:
        errors.append(f"{item_path} must not be empty")
    return value


def require_keys(container, keys, path, errors):
    for key in keys:
        if key not in container:
            errors.append(f"{path} is missing required key: {key}")


def _require_chapter_ids(container, key, path, errors, allow_empty=True):
    values = require_string_array(container, key, path, errors, allow_empty=allow_empty)
    for index, value in enumerate(values):
        if not re.match(r"^C\d{3}$", value):
            errors.append(f"{path}.{key}[{index}] must match Cxxx")
    return values


def _validate_read_contract(metadata, path, errors):
    contract = require_object(metadata, "reading_contract", path, errors)
    if not contract:
        return
    require_keys(contract, required_keys("metadata.reading_contract"), f"{path}.reading_contract", errors)
    scope = contract.get("scope")
    if scope not in COVERAGE_SCOPES:
        errors.append(f"{path}.reading_contract.scope must be one of {sorted(COVERAGE_SCOPES)}")
    mode = contract.get("reading_mode")
    if mode not in READING_MODES:
        errors.append(f"{path}.reading_contract.reading_mode must be one of {sorted(READING_MODES)}")
    targets = _require_chapter_ids(contract, "target_chapters", f"{path}.reading_contract", errors, allow_empty=True)
    if scope == "thematic" and not targets:
        errors.append(f"{path}.reading_contract.target_chapters must not be empty when scope=thematic")
    themes = require_string_array(contract, "target_themes", f"{path}.reading_contract", errors, allow_empty=True)
    if scope == "thematic" and not themes:
        errors.append(f"{path}.reading_contract.target_themes must not be empty when scope=thematic")
    filename = contract.get("chapter_disposition_file")
    if not isinstance(filename, str) or not filename.strip():
        errors.append(f"{path}.reading_contract.chapter_disposition_file must be a non-empty string")
    elif ".." in filename or Path(filename).is_absolute():
        errors.append(f"{path}.reading_contract.chapter_disposition_file must be a relative path without ..")
    manifest_hash = contract.get("source_manifest_sha256")
    if not isinstance(manifest_hash, str) or not re.match(r"^[0-9A-Fa-f]{64}$", manifest_hash):
        errors.append(f"{path}.reading_contract.source_manifest_sha256 must be a 64-char hex digest")
    if mode == "incremental":
        inherited = contract.get("inherited_from")
        if not isinstance(inherited, str) or not inherited.strip():
            errors.append(f"{path}.reading_contract.inherited_from is required when reading_mode=incremental")
    reader_status = metadata.get("reader_status")
    if reader_status is not None and reader_status not in READER_STATUSES:
        errors.append(f"{path}.reader_status must be one of {sorted(READER_STATUSES)}")


def _validate_citation_coverage(metadata, path, errors):
    coverage = require_object(metadata, "citation_coverage", path, errors)
    if not coverage:
        return
    require_keys(coverage, required_keys("metadata.citation_coverage"), f"{path}.citation_coverage", errors)
    for key in ("chapters_with_text", "chapters_cited"):
        value = coverage.get(key)
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            errors.append(f"{path}.citation_coverage.{key} must be a non-negative integer")
    ratio = coverage.get("cited_ratio")
    if not isinstance(ratio, (int, float)) or isinstance(ratio, bool) or not (0 <= ratio <= 1):
        errors.append(f"{path}.citation_coverage.cited_ratio must be a number between 0 and 1")
    _require_chapter_ids(coverage, "uncited_chapters", f"{path}.citation_coverage", errors, allow_empty=True)


def _validate_display(item, path, errors):
    """`display` 是可选的人类投影层；它不能替论点正文或证据做审计。"""
    display = item.get("display")
    if display is None:
        return
    if not isinstance(display, dict):
        errors.append(f"{path}.display must be an object, got {_type_name(display)}")
        return
    for key in ("title", "summary"):
        value = display.get(key)
        if not isinstance(value, str) or not value.strip():
            errors.append(f"{path}.display.{key} must be a non-empty string")
            continue
        limit = 18 if key == "title" else 80
        if len(value.strip()) > limit:
            errors.append(f"{path}.display.{key} must be <= {limit} characters")
    for key in ("aliases", "tags"):
        if key in display:
            require_string_array(display, key, f"{path}.display", errors, allow_empty=True)
    if "key_points" in display:
        points = require_string_array(display, "key_points", f"{path}.display", errors, allow_empty=False)
        if not 2 <= len(points) <= 4:
            errors.append(f"{path}.display.key_points must contain 2-4 items")


def validate_refs(value, path, known_sources, errors):
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = f"{path}.{key}"
            if key in {"source_refs", "basis_refs"}:
                if not isinstance(child, list):
                    errors.append(f"{child_path} must be an array")
                    continue
                for index, ref in enumerate(child):
                    if not isinstance(ref, str) or not SOURCE_REF_PATTERN.match(ref):
                        errors.append(f"{child_path}[{index}] has invalid source reference")
                        continue
                    source_id = ref.split("#", 1)[0]
                    if source_id not in known_sources:
                        errors.append(f"{child_path}[{index}] references unknown source: {source_id}")
            elif key == "source_ids" and path != "metadata":
                if not isinstance(child, list):
                    errors.append(f"{child_path} must be an array")
                    continue
                for index, source_id in enumerate(child):
                    if source_id not in known_sources:
                        errors.append(f"{child_path}[{index}] references unknown source: {source_id}")
            else:
                validate_refs(child, child_path, known_sources, errors)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            validate_refs(child, f"{path}[{index}]", known_sources, errors)


def validate_common(data, errors):
    require_keys(data, required_keys("root"), "$", errors)
    if data.get("schema_version") not in set(ACCEPTED_SCHEMA_VERSIONS):
        errors.append(f"$.schema_version must be one of {ACCEPTED_SCHEMA_VERSIONS}")

    metadata = require_object(data, "metadata", "$", errors)
    require_keys(metadata, required_keys("metadata"), "$.metadata", errors)
    source_ids = require_string_array(metadata, "source_ids", "$.metadata", errors, allow_empty=False)
    if len(source_ids) != len(set(source_ids)):
        errors.append("$.metadata.source_ids must not contain duplicates")
    for index, source_id in enumerate(source_ids):
        if not SOURCE_ID_PATTERN.match(source_id):
            errors.append(f"$.metadata.source_ids[{index}] must match S followed by three digits")
    if metadata.get("text_type") not in TEXT_TYPES:
        errors.append(f"$.metadata.text_type must be one of {sorted(TEXT_TYPES)}")
    status = metadata.get("extraction_status")
    if status not in STATUSES:
        errors.append(f"$.metadata.extraction_status must be one of {sorted(STATUSES)}")
    require_string_array(metadata, "missing_information", "$.metadata", errors)
    if status == "insufficient" and not metadata.get("missing_information"):
        errors.append("$.metadata.missing_information must explain insufficient extraction")
    if "reference_policy" in metadata and not isinstance(metadata["reference_policy"], str):
        errors.append("$.metadata.reference_policy must be a string when present")
    if "reading_coverage" in metadata:
        coverage = require_object(metadata, "reading_coverage", "$.metadata", errors)
        if coverage:
            require_keys(coverage, required_keys("metadata.reading_coverage"), "$.metadata.reading_coverage", errors)
            if not isinstance(coverage.get("complete"), bool):
                errors.append("$.metadata.reading_coverage.complete must be a boolean")
    if data.get("schema_version") == "1.3" and data.get("mode") == "single":
        _validate_read_contract(metadata, "$.metadata", errors)
        _validate_citation_coverage(metadata, "$.metadata", errors)
    if "visual_review" in metadata:
        visual = require_object(metadata, "visual_review", "$.metadata", errors)
        if visual:
            require_keys(visual, required_keys("metadata.visual_review"), "$.metadata.visual_review", errors)

    action_guide = require_array(data, "action_guide", "$", errors)
    for index, item in enumerate(action_guide):
        path = f"$.action_guide[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{path} must be an object")
            continue
        require_keys(item, required_keys("action_guide[]"), path, errors)
        if not isinstance(item.get("step"), int) or isinstance(item.get("step"), bool):
            errors.append(f"{path}.step must be an integer")
        if not isinstance(item.get("action"), str) or not item.get("action", "").strip():
            errors.append(f"{path}.action must be a non-empty string")
        if item.get("basis") not in BASES:
            errors.append(f"{path}.basis must be one of {sorted(BASES)}")
        require_string_array(item, "prerequisites", path, errors)
        require_string_array(item, "notes", path, errors)

    ai_usage = require_object(data, "ai_usage", "$", errors)
    for key in required_keys("ai_usage"):
        require_string_array(ai_usage, key, "$.ai_usage", errors)

    boundary = require_object(data, "application_boundary", "$", errors)
    for key in required_keys("application_boundary"):
        require_string_array(boundary, key, "$.application_boundary", errors)

    limitations = require_array(data, "limitations", "$", errors)
    for index, item in enumerate(limitations):
        path = f"$.limitations[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{path} must be an object")
            continue
        require_keys(item, required_keys("limitations[]"), path, errors)
        if not isinstance(item.get("issue"), str) or not item.get("issue", "").strip():
            errors.append(f"{path}.issue must be a non-empty string")
        if item.get("type") not in LIMITATION_TYPES:
            errors.append(f"{path}.type must be one of {sorted(LIMITATION_TYPES)}")

    interpretations = require_array(data, "interpretations", "$", errors)
    for index, item in enumerate(interpretations):
        path = f"$.interpretations[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{path} must be an object")
            continue
        require_keys(item, required_keys("interpretations[]"), path, errors)
        if not isinstance(item.get("content"), str) or not item.get("content", "").strip():
            errors.append(f"{path}.content must be a non-empty string")
        require_string_array(item, "basis_refs", path, errors)

    return set(source_ids), status


def validate_single(data, status, errors, schema_version="1.1"):
    detailed_schema = schema_version in ("1.2", "1.3")
    require_keys(data, required_keys("single.root"), "$", errors)
    topic = require_object(data, "core_topic", "$", errors)
    require_keys(topic, required_keys("core_topic"), "$.core_topic", errors)

    framework = require_array(data, "logic_framework", "$", errors)
    for index, item in enumerate(framework):
        path = f"$.logic_framework[{index}]"
        if isinstance(item, dict):
            require_keys(item, required_keys("logic_framework[]"), path, errors)
        else:
            errors.append(f"{path} must be an object")

    audience = require_object(data, "audience", "$", errors)
    require_string_array(audience, "target_readers", "$.audience", errors)
    require_string_array(audience, "problems_solved", "$.audience", errors)

    arguments = require_array(data, "core_arguments", "$", errors)
    if status == "complete" and not arguments:
        errors.append("$.core_arguments must not be empty when extraction is complete")
    argument_ids = set()
    for index, item in enumerate(arguments):
        path = f"$.core_arguments[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{path} must be an object")
            continue
        require_keys(item, required_keys("core_arguments[]"), path, errors)
        _validate_display(item, path, errors)
        if "argument_id" in item:
            argument_id = str(item["argument_id"])
            if not ARGUMENT_ID_PATTERN.match(argument_id):
                errors.append(f"{path}.argument_id must match Sxxx-Axx")
            elif argument_id in argument_ids:
                errors.append(f"{path}.argument_id is duplicated: {argument_id}")
            else:
                argument_ids.add(argument_id)
        elif detailed_schema:
            errors.append(f"{path}.argument_id is required in schema 1.2+")
        if detailed_schema:
            section_path = require_string_array(item, "section_path", path, errors, allow_empty=False)
            for depth, title in enumerate(section_path, 1):
                if not isinstance(title, str) or not title.strip():
                    errors.append(f"{path}.section_path[{depth}] must be a non-empty string")
        if status == "complete" and not item.get("source_refs"):
            errors.append(f"{path}.source_refs must not be empty")
        if "confidence" in item and item["confidence"] not in CONFIDENCES:
            errors.append(f"{path}.confidence must be one of {sorted(CONFIDENCES)}")
        if detailed_schema:
            if item.get("confidence") not in CONFIDENCES:
                errors.append(f"{path}.confidence is required in schema 1.2+")
            if not isinstance(item.get("confidence_basis"), str) or not item.get("confidence_basis", "").strip():
                errors.append(f"{path}.confidence_basis is required in schema 1.2+")
            if item.get("confidence") == "高" and len(set(item.get("source_refs") or [])) < 2:
                errors.append(f"{path}.confidence=高 requires at least two distinct source_refs")
        if schema_version == "1.3":
            statement_type = item.get("statement_type")
            if statement_type not in STATEMENT_TYPES:
                errors.append(f"{path}.statement_type is required in schema 1.3 and must be one of {sorted(STATEMENT_TYPES)}")
            if statement_type in {"综合归纳", "解读"}:
                basis_refs = require_string_array(item, "basis_refs", path, errors, allow_empty=False)
                if not basis_refs:
                    errors.append(f"{path}.basis_refs must not be empty when statement_type={statement_type}")
        if "confidence_basis" in item and not isinstance(item["confidence_basis"], str):
            errors.append(f"{path}.confidence_basis must be a string when present")
        # 可验证性（论点级，与置信度正交）：unverifiable 必须说明缺什么依据
        if "verifiability" in item:
            if item["verifiability"] not in VERIFIABILITY:
                errors.append(f"{path}.verifiability must be one of {sorted(VERIFIABILITY)}")
            elif item["verifiability"] == "unverifiable":
                reason = item.get("verifiability_reason")
                if not isinstance(reason, str) or not reason.strip():
                    errors.append(
                        f"{path}.verifiability=unverifiable requires non-empty verifiability_reason"
                    )
        if "evidence_type" in item and item["evidence_type"] not in EVIDENCE_TYPES:
            errors.append(f"{path}.evidence_type must be one of {sorted(EVIDENCE_TYPES)}")
        if "counter_evidence" in item:
            counter = require_array(item, "counter_evidence", path, errors)
            for c_index, c_item in enumerate(counter):
                c_path = f"{path}.counter_evidence[{c_index}]"
                if not isinstance(c_item, dict):
                    errors.append(f"{c_path} must be an object")
                    continue
                require_keys(c_item, required_keys("counter_evidence[]"), c_path, errors)
                if "reason" in c_item and not isinstance(c_item["reason"], str):
                    errors.append(f"{c_path}.reason must be a string")
        evidence = require_array(item, "evidence", path, errors)
        for evidence_index, evidence_item in enumerate(evidence):
            if not isinstance(evidence_item, dict):
                errors.append(f"{path}.evidence[{evidence_index}] must be an object")
            else:
                require_keys(evidence_item, required_keys("core_arguments[].evidence[]"), f"{path}.evidence[{evidence_index}]", errors)
                if "evidence_type" in evidence_item and evidence_item["evidence_type"] not in EVIDENCE_TYPES:
                    errors.append(f"{path}.evidence[{evidence_index}].evidence_type is invalid")
                if "confidence" in evidence_item and evidence_item["confidence"] not in CONFIDENCES:
                    errors.append(f"{path}.evidence[{evidence_index}].confidence is invalid")

    themes = data.get("theme_tree")
    if themes is not None:
        if not isinstance(themes, list):
            errors.append("$.theme_tree must be an array")
        else:
            referenced_arguments = set()
            for index, item in enumerate(themes):
                path = f"$.theme_tree[{index}]"
                if not isinstance(item, dict):
                    errors.append(f"{path} must be an object")
                    continue
                require_keys(item, required_keys("theme_tree[]"), path, errors)
                for field in ("theme", "summary"):
                    if not isinstance(item.get(field), str) or not item.get(field, "").strip():
                        errors.append(f"{path}.{field} must be a non-empty string")
                _require_chapter_ids(item, "chapter_ids", path, errors, allow_empty=False)
                theme_argument_ids = require_string_array(item, "argument_ids", path, errors, allow_empty=False)
                for argument_id in theme_argument_ids:
                    if argument_id not in argument_ids:
                        errors.append(f"{path}.argument_ids references unknown argument: {argument_id}")
                    referenced_arguments.add(argument_id)
                require_string_array(item, "source_refs", path, errors, allow_empty=False)
            if detailed_schema and status == "complete":
                if not themes:
                    errors.append("$.theme_tree must not be empty for schema 1.2+ complete assets")
                missing = sorted(argument_ids - referenced_arguments)
                if missing:
                    errors.append(f"$.theme_tree does not reference core arguments: {', '.join(missing)}")
    elif detailed_schema and status == "complete":
        errors.append("$.theme_tree is required for schema 1.2+ complete single assets")

    concepts = require_array(data, "key_concepts", "$", errors)
    for index, item in enumerate(concepts):
        path = f"$.key_concepts[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{path} must be an object")
        else:
            require_keys(item, required_keys("key_concepts[]"), path, errors)


def validate_multi(data, known_sources, errors):
    require_keys(data, required_keys("multi.root"), "$", errors)
    documents = require_array(data, "documents", "$", errors)
    if len(documents) < 2:
        errors.append("$.documents must contain at least two documents in multi mode")
    seen = set()
    for index, item in enumerate(documents):
        path = f"$.documents[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{path} must be an object")
            continue
        require_keys(item, required_keys("documents[]"), path, errors)
        source_id = item.get("source_id")
        if source_id not in known_sources:
            errors.append(f"{path}.source_id references unknown source: {source_id}")
        if source_id in seen:
            errors.append(f"{path}.source_id is duplicated: {source_id}")
        seen.add(source_id)
        if item.get("extraction_status") not in STATUSES:
            errors.append(f"{path}.extraction_status is invalid")
        for a_index, argument in enumerate(item.get("core_arguments", [])):
            if isinstance(argument, dict):
                _validate_display(argument, f"{path}.core_arguments[{a_index}]", errors)
                if "argument_id" in argument and not ARGUMENT_ID_PATTERN.match(str(argument["argument_id"])):
                    errors.append(f"{path}.core_arguments[{a_index}].argument_id must match Sxxx-Axx")

    categories = require_array(data, "category_list", "$", errors)
    for index, item in enumerate(categories):
        path = f"$.category_list[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{path} must be an object")
            continue
        require_keys(item, required_keys("category_list[]"), path, errors)
        relationships = require_array(item, "relationships", path, errors)
        for rel_index, rel in enumerate(relationships):
            if not isinstance(rel, dict):
                errors.append(f"{path}.relationships[{rel_index}] must be an object")
            else:
                require_keys(rel, required_keys("category_list[].relationships[]"), f"{path}.relationships[{rel_index}]", errors)
                if rel.get("type") not in RELATIONSHIP_TYPES:
                    errors.append(f"{path}.relationships[{rel_index}].type is invalid")

    consensus_items = require_array(data, "consensus_lib", "$", errors)
    for index, item in enumerate(consensus_items):
        path = f"$.consensus_lib[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{path} must be an object")
            continue
        require_keys(item, required_keys("consensus_lib[]"), path, errors)
        if isinstance(item.get("source_ids"), list) and len(set(item["source_ids"])) < 2:
            errors.append(f"{path}.source_ids must contain at least two distinct sources for a consensus")
        if "independence" in item and item["independence"] not in CONSENSUS_INDEPENDENCE:
            errors.append(f"{path}.independence must be one of {sorted(CONSENSUS_INDEPENDENCE)}")
        if "confidence" in item and item["confidence"] not in CONFIDENCES:
            errors.append(f"{path}.confidence must be one of {sorted(CONFIDENCES)}")

    divergences = require_array(data, "divergence_list", "$", errors)
    for index, item in enumerate(divergences):
        path = f"$.divergence_list[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{path} must be an object")
            continue
        require_keys(item, required_keys("divergence_list[]"), path, errors)
        if "classification" in item and not isinstance(item["classification"], str):
            errors.append(f"{path}.classification must be a string")
        positions = require_array(item, "positions", path, errors)
        for pos_index, position in enumerate(positions):
            pos_path = f"{path}.positions[{pos_index}]"
            if not isinstance(position, dict):
                errors.append(f"{pos_path} must be an object")
            else:
                require_keys(position, required_keys("divergence_list[].positions[]"), pos_path, errors)
        require_string_array(item, "agreement", path, errors)
        require_string_array(item, "context_differences", path, errors)

    framework = require_object(data, "integrated_framework", "$", errors)
    require_keys(framework, required_keys("integrated_framework"), "$.integrated_framework", errors)


def validate_document(data):
    errors = []
    if not isinstance(data, dict):
        return ["Root JSON value must be an object"]
    known_sources, status = validate_common(data, errors)
    mode = data.get("mode")
    schema_version = data.get("schema_version")
    if mode == "single":
        validate_single(data, status, errors, schema_version)
    elif mode == "multi":
        validate_multi(data, known_sources, errors)
    else:
        errors.append("$.mode must be 'single' or 'multi'")
    validate_refs(data, "$", known_sources, errors)
    return errors


def main():
    parser = argparse.ArgumentParser(description="Validate a FunnelRead JSON output file")
    parser.add_argument("json_file", nargs="?", help="Path to a UTF-8 JSON file, or - to read from stdin")
    parser.add_argument("--brief", action="store_true", help="Validate a chapter brief instead of a full asset")
    parser.add_argument("--results-dir", type=Path, default=None, help="With --brief: verify refs and paragraph counts against extracted text")
    args = parser.parse_args()
    if not args.json_file:
        parser.error("a JSON file path (or - for stdin) is required")
    try:
        if args.json_file == "-":
            raw = sys.stdin.read()
        else:
            raw = Path(args.json_file).read_text(encoding="utf-8-sig")
        data = json.loads(raw)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        print(f"Invalid JSON input: {exc}", file=sys.stderr)
        return 1

    if args.brief:
        from lib.briefs import validate_brief

        errors = validate_brief(data, args.results_dir)
    else:
        errors = validate_document(data)
    if errors:
        kind = "chapter brief" if args.brief else "asset"
        print(f"Validation failed with {len(errors)} error(s) in {kind}:", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 1
    if args.brief:
        print(f"Valid chapter brief: {data['chapter_id']} ({data['title']})")
    else:
        print(f"Valid FunnelRead {data['mode']} output: {data['metadata']['title']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
