"""v2 投影适配器与 CLI 薄客户端测试。"""

import json
import tempfile
import unittest
from pathlib import Path

from funnelread.cli import main
from funnelread.engine.session import ReadingSession
from funnelread.projections.report_v1 import RENDERER, render_report_v1
from funnelread.projects.personal import create_project
from funnelread.readers import DeterministicReader

REPO = Path(__file__).resolve().parents[1]
FIXTURE = REPO / "tests" / "fixtures" / "plain-text" / "book.md"


def _prepared(tmp: Path):
    proj = create_project(tmp / "p", "夹具书")
    session = ReadingSession(proj, DeterministicReader(claims_per_chapter=2), "S900")
    session.prepare(FIXTURE.read_text(encoding="utf-8"), title="夹具书")
    session.read()
    session.assemble(session.merge())
    return proj


@unittest.skipUnless(RENDERER.exists(), "0.x report renderer not present")
class TestReportProjection(unittest.TestCase):
    def test_projection_binds_asset_hash_and_store_pointer(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = _prepared(Path(tmp))
            result = render_report_v1(proj, "S900")
            text = Path(result["path"]).read_text(encoding="utf-8")
            self.assertIn("funnelread_projection: report-v1", text)
            # frontmatter 绑定的是资产哈希（不是报告自身哈希）
            from funnelread.core.store import sha256_file
            asset_hash = sha256_file(proj.asset_path("S900"))
            self.assertIn(asset_hash, text)
            # Store 指针可取回同一字节
            link = proj.store.links / "S900" / "report.md"
            self.assertEqual(proj.store.resolve(link), Path(result["path"]).read_bytes())

    def test_missing_asset_raises_not_silent(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = create_project(Path(tmp) / "p", "空")
            with self.assertRaises(FileNotFoundError):
                render_report_v1(proj, "S900")


class TestCli(unittest.TestCase):
    def test_init_prepare_run_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = str(Path(tmp) / "p")
            self.assertEqual(main(["init", root, "--title", "夹具书"]), 0)
            self.assertEqual(main(["ingest", root, str(FIXTURE), "--source-id", "S900"]), 0)
            self.assertEqual(main(["run", root, "--source-id", "S900"]), 0)
            self.assertEqual(main(["gate", root, "--source-id", "S900"]), 0)
            self.assertEqual(main(["status", root]), 0)
            best = json.loads((Path(root) / "releases" / "best.json").read_text(encoding="utf-8"))
            self.assertEqual(best["books"]["S900"]["best_version"], "v1")

    def test_gate_failure_blocks_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "p"
            main(["init", str(root), "--title", "夹具书"])
            main(["ingest", str(root), str(FIXTURE), "--source-id", "S900"])
            main(["run", str(root), "--source-id", "S900", "--no-release"])
            # 在简报里注入虚构锚点 → 装配后门禁失败 → run 返回 1 且不发布
            brief_path = root / "reading" / "S900" / "briefs" / "C001.json"
            brief = json.loads(brief_path.read_text(encoding="utf-8"))
            brief["claims"][0]["source_refs"] = ["S900#C001-P0099"]
            brief_path.write_text(json.dumps(brief, ensure_ascii=False), encoding="utf-8")
            self.assertEqual(main(["run", str(root), "--source-id", "S900"]), 1)
            self.assertFalse((root / "releases" / "best.json").exists())


if __name__ == "__main__":
    unittest.main()
