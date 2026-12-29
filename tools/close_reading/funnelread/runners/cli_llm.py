"""内置 runner：调用 OpenAI 兼容端点做精读。

**零依赖**：只用标准库 ``urllib``，不引入 SDK。任何兼容
``/chat/completions`` 的服务都能用（OpenAI、DeepSeek、本地 vLLM/Ollama 等）。

配置（写在 ``project.json`` 的 ``reader.cli_llm``）::

    {
      "base_url": "https://api.example.com/v1",
      "model": "some-model",
      "api_key_env": "MY_API_KEY",     # 从环境变量读密钥，不写进项目文件
      "timeout": 120,
      "temperature": 0
    }

安全约定：**密钥只从环境变量读**，绝不写进 project.json（项目可分享/可备份）。
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Dict, Optional

SYSTEM_PROMPT = """你是严谨的精读助手。你只做一件事：把给定的章节原文读成结构化简报。

硬规则：
1. 每条 claim 必须带 source_refs，指向原文中真实存在的锚点（形如 S001#C003-P0002）。
2. 不得虚构原文、页码、数字、作者结论或操作步骤。找不到依据就不写。
3. 区分「原文主张」与「综合归纳」「解读」；后两者必须能被原文支撑。
4. 数字必须与原文完全一致，不得换算或四舍五入。
5. 只输出 JSON，不要任何解释性文字或 Markdown 代码围栏。"""


class CliLlmRunner:
    """把 prompt 转成一次 chat completion 调用，返回结构化结果。"""

    def __init__(self, config: Optional[Dict] = None):
        config = dict(config or {})
        self.base_url = (config.get("base_url") or os.environ.get("FUNNELREAD_LLM_BASE_URL") or "").rstrip("/")
        self.model = config.get("model") or os.environ.get("FUNNELREAD_LLM_MODEL") or ""
        self.api_key_env = config.get("api_key_env") or "FUNNELREAD_LLM_API_KEY"
        self.timeout = int(config.get("timeout") or 120)
        self.temperature = config.get("temperature", 0)
        self.project_root = config.get("project_root")
        self._checked = False

    # ---------- 配置校验 ----------

    def _ensure_configured(self) -> None:
        if self._checked:
            return
        missing = []
        if not self.base_url:
            missing.append("base_url（或环境变量 FUNNELREAD_LLM_BASE_URL）")
        if not self.model:
            missing.append("model（或环境变量 FUNNELREAD_LLM_MODEL）")
        if not os.environ.get(self.api_key_env):
            missing.append(f"环境变量 {self.api_key_env}（密钥不写进项目文件）")
        if missing:
            raise RuntimeError(
                "cli_llm runner 未配置完整，缺少：" + "；".join(missing) +
                "\n在 project.json 的 reader.cli_llm 里配置 base_url/model，"
                "并设置环境变量提供密钥。"
            )
        self._checked = True

    # ---------- runner 协议 ----------

    def __call__(self, prompt: Dict) -> Dict:
        self._ensure_configured()
        action = prompt.get("action")
        if action == "read_chapter":
            user = self._chapter_prompt(prompt)
        elif action == "review_merge":
            user = self._merge_prompt(prompt)
        elif action == "propose_structure":
            user = self._structure_prompt(prompt)
        elif action == "answer_question":
            user = f"只依据下面的资产内容回答问题。\n\n问题：{prompt.get('question')}\n\n资产：\n{prompt.get('asset_text')}"
        else:
            raise ValueError(f"cli_llm runner 不支持的动作: {action!r}")
        started = time.monotonic()
        text = self._complete(user)
        elapsed = time.monotonic() - started
        self._record_calibration(text, elapsed)
        return _parse_json_object(text)

    def _record_calibration(self, text: str, elapsed: float) -> None:
        """记录实测速度供 estimate 自校准。失败不影响阅读。"""
        if not self.project_root or elapsed <= 0:
            return
        try:
            from pathlib import Path as _Path

            from funnelread.engine.estimate import estimate_tokens, record_calibration
            from funnelread.projects.personal import PersonalProject, ProjectManifest

            root = _Path(self.project_root)
            manifest_path = root / "project.json"
            if not manifest_path.exists():
                return
            project = PersonalProject(root, ProjectManifest.load(manifest_path))
            record_calibration(project, tokens=estimate_tokens(text), seconds=elapsed)
        except Exception:  # noqa: BLE001 - 校准失败不该影响阅读
            return

    # ---------- prompt 构造 ----------

    @staticmethod
    def _chapter_prompt(prompt: Dict) -> str:
        req = prompt.get("requirements") or {}
        fmt = prompt.get("output_format") or {}
        return (
            f"章节：{prompt.get('chapter_id')} {prompt.get('title')}\n"
            f"阅读范围：{prompt.get('scope')}\n"
            f"补充要求：{prompt.get('instruction') or '无'}\n"
            f"最多产出 {req.get('max_claims', 6)} 条 claim。\n\n"
            f"输出 JSON 结构：\n{json.dumps(fmt, ensure_ascii=False, indent=2)}\n\n"
            f"章节原文（含锚点标记）：\n{prompt.get('text')}"
        )

    @staticmethod
    def _merge_prompt(prompt: Dict) -> str:
        return (
            "下面是跨章聚类得到的候选论点。请复核：合并是否只做了减法、有没有新增原文没有的主张。\n"
            "返回 JSON：{\"approved\": true/false, \"edits\": [], \"reason\": \"...\"}\n\n"
            + json.dumps(prompt.get("clusters"), ensure_ascii=False)[:20000]
        )

    @staticmethod
    def _structure_prompt(prompt: Dict) -> str:
        return (
            f"为来源 {prompt.get('source_id')} 的无标题长文提议语义切章。\n"
            "必须连续覆盖全部段落、不重叠、不改写正文。\n"
            "返回 JSON：{\"sections\": [{\"chapter_id\": \"C001\", \"heading\": \"...\", "
            "\"start_paragraph\": 1, \"end_paragraph\": 5}]}\n\n"
            f"原文：\n{prompt.get('text')}"
        )

    # ---------- HTTP ----------

    def _complete(self, user: str) -> str:
        body = json.dumps({
            "model": self.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user},
            ],
            "temperature": self.temperature,
        }).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {os.environ.get(self.api_key_env, '')}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:500]
            raise RuntimeError(f"LLM 端点返回 {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"无法连接 LLM 端点 {self.base_url}: {exc.reason}") from exc
        try:
            return payload["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError(f"LLM 响应结构异常: {json.dumps(payload, ensure_ascii=False)[:300]}") from exc


def _parse_json_object(text: str) -> Dict:
    """从模型输出里取出 JSON 对象，容忍代码围栏与前后废话。"""
    text = (text or "").strip()
    if text.startswith("```"):
        lines = [ln for ln in text.splitlines() if not ln.strip().startswith("```")]
        text = "\n".join(lines).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise RuntimeError(f"模型输出不是 JSON 对象：{text[:200]}")
    candidate = text[start : end + 1]
    try:
        return json.loads(candidate)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"模型输出 JSON 解析失败：{exc}；片段：{candidate[:200]}") from exc
