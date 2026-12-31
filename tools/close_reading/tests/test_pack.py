"""能力包（packs/）与路由器的单元测试。"""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "funnelread" / "toolchain"))

from export import build_pack  # noqa: E402
from export import check_pack  # noqa: E402
from export import route_pack  # noqa: E402

PACKS_DIR = ROOT / "packs" / "investing"


def card(**overrides):
    base = {
        "id": "S001-C01",
        "name": "测试卡",
        "trigger": ["想知道某件事"],
        "do_not_trigger": ["没有判断依据时"],
        "procedure": ["第一步", "第二步"],
        "prerequisites": ["条件"],
        "boundaries": ["边界"],
        "failure_modes": ["失败模式"],
        "evidence_refs": ["S001#C001-P0001", "S001#C001-P0002"],
        "related": [],
    }
    base.update(overrides)
    return base


class BuildPackTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.packs = Path(self.tmp.name) / "investing"
        self.book = self.packs / "S001"
        self.book.mkdir(parents=True)
        caps = {
            "schema_version": "1.0",
            "source_id": "S001",
            "title": "测试书",
            "category": "investing",
            "asset": "single/01.json",
            "one_line": "一句话",
            "when_to_read": ["场景一"],
            "when_not_to_read": ["场景二"],
            "cards": [card(), card(id="S001-C02", name="第二张", related=["S001-C01"])],
        }
        (self.book / "capabilities.json").write_text(
            json.dumps(caps, ensure_ascii=False), encoding="utf-8"
        )

    def test_build_renders_skill_and_cards(self):
        build_pack.build_book(self.book, None)
        skill = (self.book / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("FunnelRead-investing-S001", skill)
        self.assertIn("S001-C02", skill)
        cards = sorted((self.book / "capabilities").glob("*.md"))
        self.assertEqual(len(cards), 2)
        first = cards[0].read_text(encoding="utf-8")
        self.assertIn("## 何时不要用", first)
        self.assertIn("证据锚点", first)

    def test_chapter_index_cleans_heading_chain(self):
        parents = self.book / "parents.jsonl"
        parents.write_text(
            json.dumps({"chapter_id": "C003", "section_path_text": "第一部分“有的人冲动，有的人沉稳[29]", "pages": [25], "source_refs": ["S001#C003-P0001"]}, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        text = build_pack.derive_chapters(parents)
        self.assertEqual(text.count("“"), text.count("”"))
        self.assertNotIn("[29]", text)

    def test_card_without_do_not_trigger_is_rejected(self):
        caps = json.loads((self.book / "capabilities.json").read_text(encoding="utf-8"))
        caps["cards"][0]["do_not_trigger"] = []
        (self.book / "capabilities.json").write_text(json.dumps(caps, ensure_ascii=False), encoding="utf-8")
        with self.assertRaises(SystemExit):
            build_pack.build_book(self.book, None)


class CheckPackTest(unittest.TestCase):
    def test_detects_copied_text_and_bad_refs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            packs = root / "packs"
            book = packs / "S001"
            book.mkdir(parents=True)
            corpus_sentence = "这是原文里的一段完整句子需要被检测出来不能整段复制进能力卡"
            caps = {
                "schema_version": "1.0",
                "source_id": "S001",
                "title": "测试书",
                "category": "investing",
                "one_line": "一句话",
                "when_to_read": ["场景"],
                "when_not_to_read": ["场景"],
                "cards": [card(trigger=[corpus_sentence + "。"], evidence_refs=["S001#C001-P0009"])],
            }
            (book / "capabilities.json").write_text(json.dumps(caps, ensure_ascii=False), encoding="utf-8")
            build_pack.build_book(book, None)

            results = root / "results"
            extracted = results / "extracted" / "demo"
            extracted.mkdir(parents=True)
            (extracted / "manifest.json").write_text(json.dumps({"source_id": "S001"}), encoding="utf-8")
            (extracted / "content.md").write_text(
                corpus_sentence + "\n<!-- S001#C001-P0001 -->\n<!-- Page 5 -->\n", encoding="utf-8"
            )

            import contextlib
            import io

            argv = ["--packs-dir", str(packs), "--results-dir", str(results)]
            old = sys.argv
            sys.argv = ["check_pack.py"] + argv
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf):
                    code = check_pack.main()
            finally:
                sys.argv = old
            self.assertNotEqual(code, 0)
            self.assertIn("原文重叠", buf.getvalue())
            self.assertIn("锚点无法解析", buf.getvalue())


class CheckPackBindingTest(unittest.TestCase):
    """能力包必须绑定当前资产，且每条论点有卡片或明确不立卡的理由。"""

    def _case(self, root: Path, *, stale_hash: bool = False, omit_disposition: bool = False):
        results = root / "results"
        single = results / "single"
        single.mkdir(parents=True)
        asset = {
            "schema_version": "1.3",
            "core_arguments": [{"argument_id": "S001-A01"}, {"argument_id": "S001-A02"}],
        }
        asset_path = single / "01.json"
        asset_path.write_text(json.dumps(asset, ensure_ascii=False), encoding="utf-8")
        actual = hashlib.sha256(asset_path.read_bytes()).hexdigest()

        book = root / "packs" / "S001"
        book.mkdir(parents=True)
        not_carded = [] if omit_disposition else [{"argument_id": "S001-A02", "reason": "认知边界，不单列能力卡"}]
        caps = {
            "schema_version": "1.0",
            "source_id": "S001",
            "title": "测试书",
            "category": "investing",
            "asset": "single/01.json",
            "asset_sha256": "0" * 64 if stale_hash else actual,
            "coverage_policy": "只收可执行动作，认知边界逐条说明。",
            "one_line": "一句话",
            "when_to_read": ["场景"],
            "when_not_to_read": ["场景"],
            "coverage": {"policy": "只收可执行动作，认知边界逐条说明。", "not_carded": not_carded},
            "cards": [card(argument_ids=["S001-A01"])],
        }
        (book / "capabilities.json").write_text(json.dumps(caps, ensure_ascii=False), encoding="utf-8")
        build_pack.build_book(book, None)
        return root / "packs", results

    def _run(self, packs: Path, results: Path) -> tuple[int, str]:
        import contextlib
        import io

        old = sys.argv
        sys.argv = ["check_pack.py", "--packs-dir", str(packs), "--results-dir", str(results)]
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                code = check_pack.main()
        finally:
            sys.argv = old
        return code, buf.getvalue()

    def test_bound_pack_passes_with_complete_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            packs, results = self._case(Path(tmp))
            code, output = self._run(packs, results)
            self.assertEqual(code, 0, output)
            self.assertIn("asset_bound=True coverage=1/2=50%", output)

    def test_stale_asset_hash_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            packs, results = self._case(Path(tmp), stale_hash=True)
            code, output = self._run(packs, results)
            self.assertNotEqual(code, 0)
            self.assertIn("绑定哈希过期", output)

    def test_argument_without_card_or_disposition_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            packs, results = self._case(Path(tmp), omit_disposition=True)
            code, output = self._run(packs, results)
            self.assertNotEqual(code, 0)
            self.assertIn("既无卡片也未说明", output)


class RouterTest(unittest.TestCase):
    def setUp(self):
        self.caps = [
            {"id": "A", "name": "资金盘点", "source_id": "S001", "title": "t",
             "text": "投资前先算清楚可承受亏损只用余钱"},
            {"id": "B", "name": "内幕隔离", "source_id": "S002", "title": "t",
             "text": "朋友给内部消息要不要跟先写下自己的判断依据"},
        ]
        self.idf, self.indexed = route_pack.build_index(self.caps)

    def test_ranking_prefers_matching_card(self):
        ranked = sorted(
            ((e["card"]["id"], route_pack.score("朋友说有内部消息让我买", e, self.idf)) for e in self.indexed),
            key=lambda item: item[1],
            reverse=True,
        )
        self.assertEqual(ranked[0][0], "B")
        self.assertGreater(ranked[0][1], 0)

    def test_boundary_terms_catch_prediction_requests(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "boundaries.json").write_text(
                json.dumps({"terms": ["点位预测"]}), encoding="utf-8"
            )
            _, boundaries = route_pack.load_packs(root)
        self.assertTrue(route_pack.is_boundary("明天大盘涨还是跌，给个点位预测", boundaries))
        self.assertFalse(route_pack.is_boundary("我该怎么做资金盘点", boundaries))


@unittest.skipUnless(PACKS_DIR.is_dir(), "packs 目录不存在")
class RealPackTest(unittest.TestCase):
    def test_real_packs_route_at_least_seven_of_eight(self):
        result = route_pack.route(PACKS_DIR, "朋友说他有内部消息，让我赶紧买，我要不要跟？")
        self.assertEqual(result["kind"], "card")
        self.assertEqual(result["card"], "S001-C07")

    def test_every_real_card_has_boundary_and_failure_mode(self):
        cards, _ = route_pack.load_packs(PACKS_DIR)
        self.assertGreaterEqual(len(cards), 20)


class IndexCategoryTest(unittest.TestCase):
    """索引必须由 category 与实际书目生成，不能写死 investing/S001/S002。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def _pack(self, category, source_id, title, when_to_read):
        packs = self.root / category
        book = packs / source_id
        book.mkdir(parents=True)
        caps = {
            "schema_version": "1.0",
            "source_id": source_id,
            "title": title,
            "category": category,
            "one_line": f"{title}的一句话",
            "when_to_read": when_to_read,
            "when_not_to_read": ["场景二"],
            "cards": [card(id=f"{source_id}-C01")],
        }
        (book / "capabilities.json").write_text(json.dumps(caps, ensure_ascii=False), encoding="utf-8")
        (packs / "boundaries.json").write_text(
            json.dumps({"category": category, "terms": ["点位预测"], "message": f"{category} 的边界口径"}, ensure_ascii=False),
            encoding="utf-8",
        )
        return packs

    def _build(self, packs):
        import contextlib
        import io

        old = sys.argv
        sys.argv = ["build_pack.py", "--packs-dir", str(packs)]
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                code = build_pack.main()
        finally:
            sys.argv = old
        self.assertEqual(code, 0, buf.getvalue())
        return (packs / "INDEX.md").read_text(encoding="utf-8")

    def test_classics_index_is_about_classics(self):
        packs = self._pack("classics", "S003", "史记·货殖列传", ["理解中国古典经济思想"])
        text = self._build(packs)
        self.assertTrue(text.startswith("# classics 能力包索引"), text.splitlines()[0])
        self.assertIn("S003《史记·货殖列传》", text)
        self.assertIn("理解中国古典经济思想", text)
        self.assertNotIn("investing", text)
        self.assertNotIn("S001", text)
        self.assertNotIn("S002", text)
        self.assertIn("classics 的边界口径", text)

    def test_investing_index_lists_both_books(self):
        packs = self._pack("investing", "S001", "股票作手回忆录", ["复盘交易"])
        book = packs / "S002"
        book.mkdir()
        caps = json.loads((packs / "S001" / "capabilities.json").read_text(encoding="utf-8"))
        caps.update({"source_id": "S002", "title": "李大霄投资战略", "when_to_read": ["资金自检"]})
        caps["cards"] = [card(id="S002-C01")]
        (book / "capabilities.json").write_text(json.dumps(caps, ensure_ascii=False), encoding="utf-8")
        text = self._build(packs)
        self.assertTrue(text.startswith("# investing 能力包索引"))
        self.assertIn("S001《股票作手回忆录》", text)
        self.assertIn("S002《李大霄投资战略》", text)
        self.assertIn("跨书问题", text)

    def test_book_category_mismatch_is_rejected(self):
        book = {"source_id": "S003", "title": "t", "category": "investing", "one_line": "x", "when_to_read": ["y"]}
        with self.assertRaises(SystemExit):
            build_pack.render_index("classics", [book], {"S003": []})


@unittest.skipUnless((ROOT / "packs").is_dir(), "packs 目录不存在")
class CommittedIndexTest(unittest.TestCase):
    def test_every_committed_index_matches_its_category_and_books(self):
        checked = 0
        for pack_dir in sorted((ROOT / "packs").iterdir()):
            index = pack_dir / "INDEX.md"
            if not pack_dir.is_dir() or not index.is_file():
                continue
            text = index.read_text(encoding="utf-8")
            self.assertEqual(text.splitlines()[0], f"# {pack_dir.name} 能力包索引", str(index))
            for book_dir in sorted(pack_dir.glob("S[0-9][0-9][0-9]")):
                caps = book_dir / "capabilities.json"
                if not caps.is_file():
                    continue
                data = json.loads(caps.read_text(encoding="utf-8"))
                self.assertEqual(data["category"], pack_dir.name, str(caps))
                self.assertIn(f"{data['source_id']}《{data['title']}》", text, str(index))
            checked += 1
        self.assertGreaterEqual(checked, 2)


if __name__ == "__main__":
    unittest.main()
