"""Tests for the opt-in --fast content-addressed check cache.

All fixtures live in a TemporaryDirectory; nothing writes to
tests/fixtures/plain-text/out, so parallel tasks never collide.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "funnelread" / "toolchain"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "export"))

from lib import check_cache  # noqa: E402
import run_checks  # noqa: E402


FAKE_CHECK = '''\
import argparse
import hashlib
import json
from pathlib import Path

p = argparse.ArgumentParser()
p.add_argument("--results-dir", required=True)
p.add_argument("--output")
p.add_argument("--tag", default="v1")
a = p.parse_args()

sources = {}
for f in sorted(Path(a.results_dir).glob("extracted/*/content.md")):
    sources[f.parent.name] = hashlib.sha256(f.read_bytes()).hexdigest()
payload = {"tag": a.tag, "sources": sources}
if a.output:
    out = Path(a.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
print("fake-check: sources=%d" % len(sources))
'''


class CheckCacheTests(unittest.TestCase):
    def test_detached_project_pack_and_asset_invalidate_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "tools" / "close_reading"
            project = root / "data" / "project" / "sample"
            pack = root / "data" / "packs" / "sample" / "S900" / "capabilities.json"
            asset = project / "asset" / "S900.json"
            for path in (pack, asset):
                path.parent.mkdir(parents=True)
                before = check_cache.inputs_hash(source, project)
                path.write_text("{}", encoding="utf-8")
                self.assertNotEqual(check_cache.inputs_hash(source, project), before)

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.results = self.root / "out"
        (self.results / "extracted" / "S1").mkdir(parents=True)
        (self.results / "extracted" / "S2").mkdir(parents=True)
        (self.results / "single").mkdir(parents=True)
        (self.results / "quality" / "logs").mkdir(parents=True)
        (self.results / "extracted" / "S1" / "content.md").write_text("alpha", encoding="utf-8")
        (self.results / "extracted" / "S2" / "content.md").write_text("beta", encoding="utf-8")
        (self.results / "extracted" / "S1" / "parents.jsonl").write_text("{}\n", encoding="utf-8")
        (self.results / "single" / "a.json").write_text('{"x": 1}\n', encoding="utf-8")
        self.script = self.root / "fake_check.py"
        self.script.write_text(FAKE_CHECK, encoding="utf-8")
        self.log_dir = self.results / "quality" / "logs"
        self.command = [
            sys.executable,
            str(self.script),
            "--results-dir",
            str(self.results),
            "--output",
            str(self.results / "quality" / "out.json"),
            "--tag",
            "v1",
        ]

    def _fast(self) -> dict:
        return run_checks.run(
            self.root,
            self.command,
            self.log_dir,
            fast=True,
            results_dir=self.results,
        )

    def _quality_json(self) -> dict:
        return json.loads((self.results / "quality" / "out.json").read_text(encoding="utf-8"))

    def test_a_cache_hit_preserves_semantics(self) -> None:
        first = self._fast()
        first_json = self._quality_json()
        self.assertNotIn(check_cache.HIT_MARKER, first["tail"])
        self.assertEqual(len(list(check_cache.cache_dir(self.results).glob("*.json"))), 1)

        second = self._fast()
        second_json = self._quality_json()

        self.assertIn(check_cache.HIT_MARKER, second["tail"])
        self.assertEqual(
            [line for line in second["tail"] if line != check_cache.HIT_MARKER],
            first["tail"],
        )
        self.assertEqual(second["command"], first["command"])
        self.assertEqual(second["returncode"], first["returncode"])
        self.assertEqual(second["ok"], first["ok"])
        # quality/*.json parsed and compared; no generated_at in these reports.
        self.assertEqual(second_json, first_json)
        self.assertEqual(len(list(check_cache.cache_dir(self.results).glob("*.json"))), 1)

    def test_b_input_change_invalidates(self) -> None:
        self._fast()
        old_sources = self._quality_json()["sources"]
        digest_before = check_cache.inputs_hash(self.root, self.results)

        (self.results / "extracted" / "S1" / "content.md").write_text(
            "alpha changed", encoding="utf-8"
        )
        digest_after = check_cache.inputs_hash(self.root, self.results)
        self.assertNotEqual(digest_before, digest_after)

        entry = self._fast()
        new_sources = self._quality_json()["sources"]

        self.assertNotIn(check_cache.HIT_MARKER, entry["tail"])
        self.assertNotEqual(new_sources["S1"], old_sources["S1"])
        self.assertEqual(new_sources["S2"], old_sources["S2"])
        self.assertEqual(len(list(check_cache.cache_dir(self.results).glob("*.json"))), 2)

        # A third run settles on the new entry and hits again.
        again = self._fast()
        self.assertIn(check_cache.HIT_MARKER, again["tail"])
        self.assertEqual(self._quality_json()["sources"], new_sources)

    def test_c_default_mode_unchanged(self) -> None:
        first = run_checks.run(self.root, self.command, self.log_dir)
        first_json = self._quality_json()
        self.assertFalse(check_cache.cache_dir(self.results).exists())
        self.assertNotIn(check_cache.HIT_MARKER, first["tail"])

        second = run_checks.run(self.root, self.command, self.log_dir)
        self.assertFalse(check_cache.cache_dir(self.results).exists())
        self.assertNotIn(check_cache.HIT_MARKER, second["tail"])
        self.assertEqual(self._quality_json(), first_json)

    def test_d_imported_module_change_invalidates(self) -> None:
        """改被导入的 lib 模块必须让缓存失效，否则门禁会对坏代码报绿。"""
        helper_dir = self.root / "funnelread" / "toolchain" / "lib"
        helper_dir.mkdir(parents=True)
        (helper_dir / "__init__.py").write_text("", encoding="utf-8")
        helper = helper_dir / "helper.py"
        helper.write_text("VALUE = 'first'\n", encoding="utf-8")
        script = self.root / "importing_check.py"
        script.write_text(
            "import sys\n"
            f"sys.path.insert(0, {str(self.root / 'funnelread' / 'toolchain')!r})\n"
            "from lib import helper\n"
            "print('helper=' + helper.VALUE)\n",
            encoding="utf-8",
        )
        # -B：不写 .pyc，避免同秒同长度的源码改动被字节码缓存掩盖。
        command = [sys.executable, "-B", str(script)]
        first = run_checks.run(
            self.root, command, self.log_dir, fast=True, results_dir=self.results
        )
        self.assertNotIn(check_cache.HIT_MARKER, first["tail"])
        hit = run_checks.run(
            self.root, command, self.log_dir, fast=True, results_dir=self.results
        )
        self.assertIn(check_cache.HIT_MARKER, hit["tail"])

        helper.write_text("VALUE = 'second-changed'\n", encoding="utf-8")
        miss = run_checks.run(
            self.root, command, self.log_dir, fast=True, results_dir=self.results
        )
        self.assertNotIn(check_cache.HIT_MARKER, miss["tail"])
        self.assertIn("helper=second-changed", "\n".join(miss["tail"]))

    def test_e_chapter_disposition_change_invalidates(self) -> None:
        """阅读契约读 chapter-disposition.json；它变了缓存必须失效。"""
        disposition = self.results / "extracted" / "S1" / "quality" / "chapter-disposition.json"
        disposition.parent.mkdir(parents=True, exist_ok=True)
        disposition.write_text('{"C001": "read_cited"}\n', encoding="utf-8")
        self._fast()
        before = check_cache.inputs_hash(self.root, self.results)
        disposition.write_text('{"C001": "not_read"}\n', encoding="utf-8")
        self.assertNotEqual(before, check_cache.inputs_hash(self.root, self.results))
        entry = self._fast()
        self.assertNotIn(check_cache.HIT_MARKER, entry["tail"])

    def test_f_upstream_report_change_invalidates(self) -> None:
        """消费上游报告的检查：上游字节变了，下游不得命中旧结论。"""
        upstream = self.results / "quality" / "upstream.json"
        upstream.write_text('{"verdict": "pass"}\n', encoding="utf-8")
        kwargs = dict(fast=True, results_dir=self.results, extra_inputs=[upstream])
        first = run_checks.run(self.root, self.command, self.log_dir, **kwargs)
        self.assertNotIn(check_cache.HIT_MARKER, first["tail"])
        hit = run_checks.run(self.root, self.command, self.log_dir, **kwargs)
        self.assertIn(check_cache.HIT_MARKER, hit["tail"])

        upstream.write_text('{"verdict": "fail"}\n', encoding="utf-8")
        miss = run_checks.run(self.root, self.command, self.log_dir, **kwargs)
        self.assertNotIn(check_cache.HIT_MARKER, miss["tail"])

    def test_g_restore_removes_output_the_cached_run_did_not_write(self) -> None:
        """失败运行不产出文件：恢复时不得把上一轮的通过结果留在磁盘上。"""
        stale = self.results / "quality" / "out.json"
        if stale.exists():
            stale.unlink()
        key = "k" * 64
        check_cache.store(
            self.results,
            key,
            {"returncode": 1, "ok": False, "tail": ["boom"]},
            "boom\n",
            self.command,
        )
        cached = check_cache.load(self.results, key)
        self.assertIsNotNone(cached)
        self.assertEqual(cached["output_contents"], [None])
        # 上一轮留下的产物：恢复这次失败运行时必须被清掉。
        stale.write_text('{"stale": true}\n', encoding="utf-8")
        entry = check_cache.restore(cached, self.command, self.log_dir)
        self.assertFalse(entry["ok"])
        self.assertFalse(stale.exists(), "缓存恢复不得留下上一轮的产物")


if __name__ == "__main__":
    unittest.main()
