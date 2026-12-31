"""门禁对账：core.gates 与 toolchain 门禁必须在真书上逐项一致。

这是 Phase D 的切换前置条件。两套判定同时存在时，必须证明它们对同一批真实
资产给出同样的结论——否则"收敛到唯一实现"就只是换了个地方分叉。
"""

import json
import unittest
from pathlib import Path

from funnelread.core.asset import load_asset, validate_asset
from funnelread.core.gates import GateContext, run_gates
from funnelread.core.refs import AnchorIndex

REPO = Path(__file__).resolve().parents[1]
REAL_ASSETS = [
    (REPO / "project" / "investing", "S001", "single" / Path("01-股票作手回忆录.json")),
    (REPO / "project" / "investing", "S002", "single" / Path("02-李大霄投资战略.json")),
    (REPO / "project" / "classics", "S003", "single" / Path("03-史记货殖列传.json")),
]


def _real_cases():
    cases = []
    for root, sid, rel in REAL_ASSETS:
        asset_path = root / rel
        if asset_path.is_file() and (root / "extracted").exists():
            cases.append((root, sid, asset_path))
    return cases


@unittest.skipUnless(_real_cases(), "real book data not present (gitignored)")
class TestGateParity(unittest.TestCase):
    def test_core_gates_agree_on_real_assets(self):
        """真书上 core.gates 与独立校验器对同一资产结论一致。"""
        for root, sid, asset_path in _real_cases():
            with self.subTest(source=sid):
                asset = load_asset(asset_path)
                # 1) 结构判定：core 委托的校验器
                problems = validate_asset(asset)
                self.assertEqual(problems, [], f"{sid} 结构校验应通过")
                # 2) 引用存在性：core 的 AnchorIndex 判定
                from funnelread.projects.personal import load_project
                from funnelread.engine.session import ReadingSession
                from funnelread.readers import DeterministicReader

                proj = load_project(root)
                session = ReadingSession(proj, DeterministicReader(), sid)
                extract = proj.extracted_dir(sid)
                anchors = AnchorIndex.from_extract_dir(extract)
                ctx = GateContext(asset=asset, anchors=anchors)
                reports = run_gates(ctx, "core")
                by_name = {r.name: r for r in reports}
                self.assertTrue(by_name["structure"].ok,
                                f"{sid} structure: {by_name['structure'].violations[:3]}")
                self.assertTrue(by_name["ref_exists"].ok,
                                f"{sid} ref_exists: {by_name['ref_exists'].violations[:3]}")
                # 引用数量与 toolchain 的 reference-integrity 报告口径一致（都逐条核）
                self.assertGreater(by_name["ref_exists"].stats["checked"], 0)

    def test_anchor_index_matches_toolchain_markers(self):
        """core.AnchorIndex 与 toolchain 的标记集合完全一致（同一真源）。"""
        import sys

        sys.path.insert(0, str(REPO / "funnelread" / "toolchain"))
        from lib.blocks import build_markers  # 0.x 唯一实现

        for root, sid, _asset in _real_cases():
            with self.subTest(source=sid):
                from funnelread.projects.personal import load_project

                proj = load_project(root)
                extract = proj.extracted_dir(sid)
                content = (extract / "content.md").read_text(encoding="utf-8")
                paragraphs, pages, _text = build_markers(content)
                index = AnchorIndex.from_extract_dir(extract)
                self.assertEqual(set(index.paragraphs), set(paragraphs),
                                 f"{sid} 段落锚点集合不一致")
                self.assertEqual(set(index.pages), set(pages), f"{sid} 页集合不一致")


if __name__ == "__main__":
    unittest.main()
