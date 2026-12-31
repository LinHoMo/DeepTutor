"""内置 runner：文件往返（离线可用，无需任何端点）。

工作方式：第一次调用把 prompt 落成 ``<workdir>/reading/<sid>/manual/<chapter>.prompt.md``，
然后把章节原文直接以**确定性基线**填充为草稿 ``.json``；你（或任意 AI）改写草稿后
重跑，runner 读取草稿作为结果。

这样"人工精读"与"智能体精读"走同一条流程：都是产出一份带锚点的简报文件。
缺草稿时用确定性草稿兜底，保证流程永不中断、也永不假装读得更深。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, Optional

from funnelread.readers.deterministic import DeterministicReader


class ManualRunner:
    """文件往返 runner。"""

    def __init__(self, workdir: Optional[str | Path] = None):
        self.workdir = Path(workdir) if workdir else Path.cwd()
        self._fallback = DeterministicReader()
        self.pending: list[str] = []  # 本轮生成了草稿、等待人改写的章节

    # ---------- 路径 ----------

    def _dir(self, source_id: str) -> Path:
        path = self.workdir / "reading" / source_id / "manual"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def draft_path(self, source_id: str, chapter_id: str) -> Path:
        return self._dir(source_id) / f"{chapter_id}.json"

    def prompt_path(self, source_id: str, chapter_id: str) -> Path:
        return self._dir(source_id) / f"{chapter_id}.prompt.md"

    # ---------- runner 协议 ----------

    def __call__(self, prompt: Dict) -> Dict:
        action = prompt.get("action")
        if action == "read_chapter":
            return self._read_chapter(prompt)
        if action == "review_merge":
            return {"approved": True, "edits": [], "reason": "manual runner: 合并默认通过"}
        if action == "propose_structure":
            return {"sections": []}
        if action == "answer_question":
            return {"answer": "", "used_arguments": [], "can_answer_from_toc": False}
        raise ValueError(f"manual runner 不支持的动作: {action!r}")

    def _read_chapter(self, prompt: Dict) -> Dict:
        source_id = prompt.get("source_id", "S000")
        chapter_id = prompt.get("chapter_id", "C000")
        draft = self.draft_path(source_id, chapter_id)
        if draft.exists():
            # 人/AI 已经写过：以草稿为准
            try:
                return json.loads(draft.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise RuntimeError(f"草稿不是合法 JSON: {draft}: {exc}") from exc
        # 首次：写 prompt 说明 + 确定性草稿
        self.prompt_path(source_id, chapter_id).write_text(
            self._render_prompt(prompt, draft), encoding="utf-8")
        from dataclasses import asdict

        from funnelread.engine.port import ReadingTask

        brief = self._fallback.read_chapter(ReadingTask(
            source_id=source_id,
            chapter_id=chapter_id,
            title=prompt.get("title", chapter_id),
            text=prompt.get("text", ""),
        ))
        draft.write_text(json.dumps(asdict(brief), ensure_ascii=False, indent=2), encoding="utf-8")
        self.pending.append(f"{source_id}/{chapter_id}")
        return asdict(brief)

    @staticmethod
    def _render_prompt(prompt: Dict, draft: Path) -> str:
        fmt = prompt.get("output_format") or {}
        return (
            f"# 待人工精读：{prompt.get('chapter_id')} {prompt.get('title')}\n\n"
            f"改写草稿：`{draft}`\n\n"
            "## 输出结构\n\n```json\n"
            + json.dumps(fmt, ensure_ascii=False, indent=2)
            + "\n```\n\n## 硬规则\n\n"
            "1. 每条 claim 必须带 `source_refs`，指向原文真实锚点。\n"
            "2. 不得虚构原文、页码、数字。\n"
            "3. 区分「原文主张」与「综合归纳」「解读」。\n\n"
            "## 章节原文\n\n" + str(prompt.get("text", ""))
        )
