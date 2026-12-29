#!/usr/bin/env python3

import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "funnelread" / "toolchain"))
import unittest

from core.validate_output import validate_document


def common(mode, source_ids):
    return {
        "schema_version": "1.0",
        "mode": mode,
        "metadata": {
            "title": "测试成果",
            "source_ids": source_ids,
            "text_type": "mixed" if mode == "multi" else "article",
            "extraction_status": "complete",
            "missing_information": [],
        },
        "action_guide": [
            {
                "step": 1,
                "action": "执行原文步骤",
                "basis": "原文方法",
                "prerequisites": [],
                "notes": [],
                "source_refs": [f"{source_ids[0]}#C001-P0002"],
            }
        ],
        "ai_usage": {
            "applicable_scenarios": ["知识整理"],
            "prerequisites": [],
            "reasoning_boundaries": ["不得外推"],
            "complementary_contexts": [],
        },
        "application_boundary": {
            "assumptions": [],
            "applicable_contexts": [],
            "excluded_contexts": [],
            "source_refs": [],
        },
        "limitations": [],
        "interpretations": [],
    }


def valid_single():
    data = common("single", ["S001"])
    data.update(
        {
            "core_topic": {
                "question": "解决什么问题",
                "conclusion": "核心结论",
                "source_refs": ["S001#C001-P0001"],
            },
            "logic_framework": [
                {"step": 1, "title": "提出问题", "summary": "说明背景", "source_refs": ["S001#C001-P0001"]}
            ],
            "audience": {"target_readers": ["研究者"], "problems_solved": ["整理知识"]},
            "core_arguments": [
                {
                    "argument": "核心论点",
                    "evidence": [{"claim": "关键论据", "source_refs": ["S001#C001-P0002"]}],
                    "source_refs": ["S001#C001-P0002"],
                }
            ],
            "key_concepts": [
                {"term": "概念", "definition": "定义", "source_refs": ["S001#C001-P0003"]}
            ],
        }
    )
    return data


def valid_multi():
    data = common("multi", ["S001", "S002"])
    data.update(
        {
            "documents": [
                {
                    "source_id": source_id,
                    "title": f"文本 {source_id}",
                    "core_topic": "共同主题",
                    "core_arguments": [{"argument": "论点", "source_refs": [f"{source_id}#C001-P0001"]}],
                    "extraction_status": "complete",
                }
                for source_id in ["S001", "S002"]
            ],
            "category_list": [
                {
                    "category": "共同路径",
                    "characteristics": "讨论同一问题",
                    "source_ids": ["S001", "S002"],
                    "relationships": [],
                }
            ],
            "consensus_lib": [
                {
                    "category": "共同路径",
                    "consensus": "共同结论",
                    "source_ids": ["S001", "S002"],
                    "source_refs": ["S001#C001-P0002", "S002#C001-P0002"],
                    "complementary_points": [],
                }
            ],
            "divergence_list": [
                {
                    "topic": "分歧主题",
                    "positions": [
                        {
                            "position": "立场甲",
                            "source_ids": ["S001"],
                            "arguments": ["论据甲"],
                            "source_refs": ["S001#C001-P0003"],
                        },
                        {
                            "position": "立场乙",
                            "source_ids": ["S002"],
                            "arguments": ["论据乙"],
                            "source_refs": ["S002#C001-P0003"],
                        },
                    ],
                    "agreement": [],
                    "context_differences": ["适用前提不同"],
                    "evidence_assessment": "证据范围不同",
                }
            ],
            "integrated_framework": {
                "core_topic": "综合主题",
                "logic_framework": ["提出问题", "比较观点"],
                "audience": ["研究者"],
            },
        }
    )
    return data


class ValidateOutputTests(unittest.TestCase):
    def test_valid_single(self):
        self.assertEqual(validate_document(valid_single()), [])

    def test_valid_multi(self):
        self.assertEqual(validate_document(valid_multi()), [])

    def test_unknown_source_reference(self):
        data = valid_single()
        data["core_arguments"][0]["source_refs"] = ["S999#C001-P0001"]
        self.assertTrue(any("unknown source" in error for error in validate_document(data)))

    def test_complete_single_requires_argument(self):
        data = valid_single()
        data["core_arguments"] = []
        self.assertTrue(any("must not be empty" in error for error in validate_document(data)))

    def test_multi_requires_two_documents(self):
        data = valid_multi()
        data["documents"] = data["documents"][:1]
        self.assertTrue(any("at least two documents" in error for error in validate_document(data)))

    def test_consensus_requires_two_sources(self):
        data = valid_multi()
        data["consensus_lib"][0]["source_ids"] = ["S001"]
        self.assertTrue(any("at least two distinct sources" in error for error in validate_document(data)))

    def test_invalid_action_basis(self):
        data = valid_single()
        data["action_guide"][0]["basis"] = "模型猜测"
        self.assertTrue(any("$.action_guide[0].basis" in error for error in validate_document(data)))

    def test_duplicate_metadata_source(self):
        data = valid_single()
        data["metadata"]["source_ids"].append("S001")
        self.assertTrue(any("must not contain duplicates" in error for error in validate_document(data)))

    def test_insufficient_requires_explanation(self):
        data = valid_single()
        data["metadata"]["extraction_status"] = "insufficient"
        data["core_arguments"] = []
        self.assertTrue(any("must explain insufficient" in error for error in validate_document(data)))

    def test_malformed_nested_reference(self):
        data = copy.deepcopy(valid_multi())
        data["divergence_list"][0]["positions"][0]["source_refs"] = ["P0001"]
        self.assertTrue(any("invalid source reference" in error for error in validate_document(data)))

    def test_new_evidence_fields_are_validated(self):
        data = valid_single()
        data["core_arguments"][0].update(
            {
                "confidence": "中",
                "evidence_type": "案例",
                "counter_evidence": [{"claim": "反例", "source_refs": ["S001#C001-P0004"], "reason": "限定条件不同"}],
            }
        )
        self.assertEqual(validate_document(data), [])

    def test_invalid_confidence_is_rejected(self):
        data = valid_single()
        data["core_arguments"][0]["confidence"] = "绝对"
        self.assertTrue(any("confidence" in error for error in validate_document(data)))

    def test_range_and_page_refs_are_accepted(self):
        data = valid_single()
        data["core_arguments"][0]["source_refs"] = ["S001#C001-P0001-P0003", "S001#p.12", "S001#section:引言"]
        self.assertEqual(validate_document(data), [])

    def test_argument_id_format_is_validated(self):
        data = valid_single()
        data["core_arguments"][0]["argument_id"] = "S001-A04"
        self.assertEqual(validate_document(data), [])
        data["core_arguments"][0]["argument_id"] = "bad-id"
        self.assertTrue(any("argument_id" in error for error in validate_document(data)))

    def test_chapterless_paragraph_ref_is_rejected(self):
        data = valid_single()
        data["core_arguments"][0]["source_refs"] = ["S001#P0001"]
        self.assertTrue(any("invalid source reference" in error for error in validate_document(data)))

    def test_schema_version_1_1_is_accepted(self):
        data = valid_single()
        data["schema_version"] = "1.1"
        self.assertEqual(validate_document(data), [])

    def test_consensus_independence_is_validated(self):
        data = valid_multi()
        data["consensus_lib"][0]["independence"] = "共享常识"
        self.assertEqual(validate_document(data), [])
        data["consensus_lib"][0]["independence"] = "未知"
        self.assertTrue(any("independence" in error for error in validate_document(data)))

    def test_action_basis_accepts_history_case(self):
        data = valid_single()
        data["action_guide"][0]["basis"] = "历史案例"
        self.assertEqual(validate_document(data), [])

    def test_visual_review_metadata_is_validated(self):
        data = valid_single()
        data["metadata"]["visual_review"] = {"file": "visual-review-record.json", "status": "partial_confirmed", "pages_reviewed": 8}
        self.assertEqual(validate_document(data), [])
        data["metadata"]["visual_review"] = {"file": "x"}
        self.assertTrue(any("visual_review" in error for error in validate_document(data)))


if __name__ == "__main__":
    unittest.main()
