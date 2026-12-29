"""来源完整性状态：把"提取跑完了"与"拿到全文了"分开。

借 deep-read-summarize 的 ``sourceStatus`` 三态，落在本仓的诚实原则上
（CHARTER 第一条：真实 > 流畅，宁可承认"没读到"，不可编造"读完了"）。

四个值的语义边界：

- ``complete``：取得的文本与用户提供的本地纯文本**逐字节一致**。
  只有本地纯文本（md/txt/html）直接摄取能满足——中间没有解析器、没有版面推断。
- ``partial``：**已知**缺了具体内容（缺页、缺章、OCR 失败段）。缺口要有记录。
- ``unknown``：提取已完成，但**完整性无法确认**。PDF 文本层、OCR、docling、
  vision、EPUB、网页、视频字幕全属此类——它们都经过了会丢东西的转换。
- ``insufficient``：内容不足以支撑精读（正文为空或过短）。

纪律：``unknown`` 下即使全部门禁通过，也不得断言取得了原始来源全文。
这条写进投影的 ``[READING-BOUNDARY]`` 行，读者一眼能看到。
"""

from __future__ import annotations

from typing import Iterable, Optional

#: 只有这些后端是"逐字节直传"，可以声称 complete。
BYTE_EXACT_BACKENDS = frozenset({"plain", "markdown", "md", "txt", "text/plain", "html"})

#: 这些后端会经过有损转换，完整性无法确认。
LOSSY_BACKENDS = frozenset({
    "text",      # pdftotext 文本层
    "ocr",       # pdftoppm + tesseract
    "docling",   # 版面模型
    "vision",    # 视觉转录
    "epub",      # spine/toc 重组
    "web",       # 正文提取
    "video",     # 字幕/转写
    "pdf",
})

#: 正文短于此长度视为内容不足（与 ingest 的可用性判定同量级）。
MIN_USABLE_CHARS = 50

VALID_STATUSES = ("complete", "partial", "unknown", "insufficient")


def status_for_backend(
    backend: str,
    *,
    known_gaps: Optional[Iterable[str]] = None,
    text_length: Optional[int] = None,
) -> str:
    """按提取后端推导来源状态。

    优先级：内容不足 > 已知缺口 > 后端能力。

    - 已知缺口（``known_gaps`` 非空）比 ``unknown`` 更精确，优先返回 ``partial``；
    - 未知后端一律 ``unknown``——**不得乐观地判 complete**，这是本函数的纪律。
    """
    if text_length is not None and text_length < MIN_USABLE_CHARS:
        return "insufficient"
    if known_gaps:
        gaps = [g for g in known_gaps if g]
        if gaps:
            return "partial"
    name = (backend or "").strip().lower()
    if name in BYTE_EXACT_BACKENDS:
        return "complete"
    # 显式列出的有损后端与任何未知后端，都落在 unknown。
    return "unknown"


def is_complete(status: Optional[str]) -> bool:
    """只有 complete 才能声称"拿到了完整来源"。"""
    return (status or "") == "complete"


def describe(status: Optional[str]) -> str:
    """给读者的一句话解释（投影与体检共用，避免两处措辞分叉）。"""
    return {
        "complete": "来源完整：取得的文本与本地纯文本逐字节一致。",
        "partial": "来源不完整：已登记具体缺口，未读部分不冒充读过。",
        "unknown": "来源完整性未确认：提取已完成，但无法断言拿到了原始全文。",
        "insufficient": "内容不足：正文过短或为空，不足以支撑精读。",
    }.get(status or "", "来源状态未知。")
