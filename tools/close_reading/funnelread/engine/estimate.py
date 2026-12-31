"""成本预估：跑之前知道要花多少 token、多久、多少钱。

**为什么需要**：用户装之前想知道"读这本书要花多少钱"。没有预估就没有决策依据。

估算方法（全部可解释、可校准）：
1. **token 估算**：中文按字符数 × 0.6，英文按词数 × 1.3——与业界经验值一致；
2. **耗时**：token ÷ 模型族 tok/s（DeepSeek/Kimi/Qwen ≈100，Claude ≈70，GPT ≈90）；
3. **费用**：按模型族单价表（每百万 token），可被配置覆盖；
4. **自校准**：每次真实调用后记录实测 tok/s，滚动平均，预估逐渐收敛到真实速度。

**不假装精确**：返回区间（低/中/高）而不是单一数字，并明确标注这是估算。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Optional

# 中文字符与 token 的经验比（CJK 常见 0.5–0.7）
CJK_TOKENS_PER_CHAR = 0.6
# 英文单词与 token 的经验比
EN_TOKENS_PER_WORD = 1.3
# 输出 token 相对输入的估计比（简报类任务经验值）
OUTPUT_RATIO = 0.35

# 模型族默认速度（tok/s）与价格（USD / 1M token，输入/输出）
MODEL_FAMILIES: Dict[str, Dict] = {
    "deepseek": {"tps": 100, "in_price": 0.27, "out_price": 1.10},
    "kimi": {"tps": 105, "in_price": 0.60, "out_price": 2.50},
    "qwen": {"tps": 100, "in_price": 0.40, "out_price": 1.20},
    "claude": {"tps": 70, "in_price": 3.00, "out_price": 15.00},
    "gpt": {"tps": 90, "in_price": 2.50, "out_price": 10.00},
    "local": {"tps": 40, "in_price": 0.0, "out_price": 0.0},
}
DEFAULT_FAMILY = "deepseek"

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_WORD_RE = re.compile(r"[A-Za-z]+")


def detect_family(model: str) -> str:
    """从模型名推断族。"""
    name = (model or "").lower()
    for family in MODEL_FAMILIES:
        if family in name:
            return family
    return DEFAULT_FAMILY


def estimate_tokens(text: str) -> int:
    """估算 token 数：中文按字、英文按词。"""
    cjk = len(_CJK_RE.findall(text))
    words = len(_WORD_RE.findall(text))
    return max(1, round(cjk * CJK_TOKENS_PER_CHAR + words * EN_TOKENS_PER_WORD))


@dataclass
class Estimate:
    """一次阅读的成本估算。"""

    chapters: int = 0
    input_chars: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0
    cost_usd: float = 0.0
    family: str = DEFAULT_FAMILY
    model: str = ""
    calibrated: bool = False
    low_seconds: float = 0.0
    high_seconds: float = 0.0

    def to_dict(self) -> Dict:
        return {
            "chapters": self.chapters,
            "input_chars": self.input_chars,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.input_tokens + self.output_tokens,
            "seconds": self.seconds,
            "seconds_range": [self.low_seconds, self.high_seconds],
            "cost_usd": round(self.cost_usd, 4),
            "family": self.family,
            "model": self.model,
            "calibrated": self.calibrated,
            "note": "估算值，非精确计费；实际取决于模型、重试与输出长度。",
        }

    def render(self) -> str:
        minutes = self.seconds / 60
        low, high = self.low_seconds / 60, self.high_seconds / 60
        lines = [
            f"章节：{self.chapters} 章 · 输入 {self.input_chars:,} 字符",
            f"Token：输入 ≈{self.input_tokens:,} · 输出 ≈{self.output_tokens:,} · "
            f"合计 ≈{self.input_tokens + self.output_tokens:,}",
            f"耗时：≈{minutes:.1f} 分钟（区间 {low:.1f}–{high:.1f}）"
            + ("（已按实测速度校准）" if self.calibrated else f"（{self.family} 族默认 {_tps(self.family):.0f} tok/s）"),
            f"费用：≈${self.cost_usd:.4f}"
            + ("（本地模型，无 API 费用）" if self.cost_usd == 0 else ""),
        ]
        return "\n".join(lines)


def _tps(family: str) -> float:
    return MODEL_FAMILIES.get(family, MODEL_FAMILIES[DEFAULT_FAMILY])["tps"]


def estimate_read(project, source_id: str, *, model: str = "",
                  family: str = "", only_chapters: Optional[list] = None,
                  calibration: Optional[Dict] = None) -> Estimate:
    """估算一次阅读的成本。

    ``calibration``: ``{"tps": 实测速度}``，来自历史调用，优先于族默认值。
    """
    from funnelread.core.prepare import from_markers

    extract = project.extracted_dir(source_id)
    content = (extract / "content.md").read_text(encoding="utf-8")
    manifest = json.loads((extract / "manifest.json").read_text(encoding="utf-8"))
    book = from_markers(content, source_id, manifest.get("title", source_id))
    wanted = set(only_chapters) if only_chapters else None
    chapters = [c for c in book.chapters if wanted is None or c.chapter_id in wanted]

    text = "\n".join(book.anchored_text(c.chapter_id) for c in chapters)
    input_tokens = estimate_tokens(text)
    output_tokens = round(input_tokens * OUTPUT_RATIO)

    resolved_family = family or detect_family(model)
    speeds = MODEL_FAMILIES.get(resolved_family, MODEL_FAMILIES[DEFAULT_FAMILY])
    tps = (calibration or {}).get("tps") or speeds["tps"]
    calibrated = bool((calibration or {}).get("tps"))

    seconds = (input_tokens + output_tokens) / max(1.0, tps)
    cost = (input_tokens / 1_000_000) * speeds["in_price"] + \
           (output_tokens / 1_000_000) * speeds["out_price"]

    return Estimate(
        chapters=len(chapters),
        input_chars=len(text),
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        seconds=round(seconds, 1),
        cost_usd=cost,
        family=resolved_family,
        model=model,
        calibrated=calibrated,
        low_seconds=round(seconds * 0.6, 1),
        high_seconds=round(seconds * 1.8, 1),
    )


# ---------- 自校准 ----------

def calibration_path(project) -> Path:
    return project.root / "reading" / ".calibration.json"


def load_calibration(project) -> Dict:
    path = calibration_path(project)
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def record_calibration(project, *, tokens: int, seconds: float) -> Dict:
    """记录一次真实调用，滚动平均更新 tok/s。"""
    if tokens <= 0 or seconds <= 0:
        return load_calibration(project)
    path = calibration_path(project)
    data = load_calibration(project)
    observed = tokens / seconds
    previous = data.get("tps")
    # 指数滑动平均：新样本权重 0.4，收敛但不过冲
    data["tps"] = round(observed if previous is None else previous * 0.6 + observed * 0.4, 2)
    data["samples"] = int(data.get("samples", 0)) + 1
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data
