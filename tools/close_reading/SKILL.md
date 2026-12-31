---
name: FunnelRead
description: 当用户需要精读或整合书籍、论文、行业报告、长文（PDF、EPUB、TXT、Markdown、HTML），要求分层萃取、来源引用、多文本分类去重、观点对比，或生成人类可读且可供 AI 复用的知识资产时使用。默认主题精读：先声明主题范围与章节处置，再做分层萃取；需要全书精读时显式切换 full（100% 有正文章节读+处置）。阅读执行体可插拔（智能体/规则/人类），内核与门禁不依赖任何特定 harness。
version: 0.27.1
agent_created: true
---

# 漏斗精读 FunnelRead

把长文本读成**可核对的知识**：每条主张回到原文锚点，每次"读过"留下机器可验证的痕迹。
不是读后感生成器，也不是通用 RAG 平台。宗旨见 `CHARTER.md`，架构见 `ARCHITECTURE.md`。

## 何时用

- 一份书、论文、报告或长文，需要"读懂并留下可核对的知识"。
- 两份以上同主题文本，需要分类、去重、合并共识、对称呈现分歧。
- 已有资产需要补章节覆盖、修引用、做质量复核或导出能力包。

不用于：普通短摘要、单段问答、没有原文依据的发挥。

## 台面：一个包，一个入口

```bash
python -m funnelread init <project> --title "<书名>"        # 建个人项目
python -m funnelread ingest <project> <book.md> --source-id S001
python -m funnelread run <project> --source-id S001         # 读+合并+装配+门禁+发布
python -m funnelread status <project>
```

`run` 默认用确定性执行体（零模型基线）。要智能体精读，在 Python 里注入 runner：

```python
from funnelread.projects import load_project
from funnelread.readers import AgentReader
from funnelread.engine.session import ReadingSession

session = ReadingSession(load_project("<project>"), AgentReader(my_runner), "S001")
session.read(); asset = session.assemble(session.merge()); session.gate("standard")
```

`my_runner(prompt) -> dict` 是唯一需要实现的接口（四动作协议见 `funnelread/engine/port.py`）。
换 harness = 换一个 runner，内核与门禁零改动。人类批注走 `HumanReader(worksheet)`。

## 五步与产物

1. **定界**：切章、节、段，赋稳定锚点 `Sxxx#Cxxx-Pxxxx` 与 `section_path`。无标题不虚构章节；
   可由执行体提议 `structure_map`（连续覆盖、只重组不改写）。
2. **萃取**：先声明 `reading_contract`（`scope=thematic|full`），逐章读并写简报
   `reading/<sid>/briefs/<cid>.json`，每条 claim 必带真实锚点。
3. **合并**：跨章聚类去重，**只做减法**；冲突不取平均，分别列来源与前提。
4. **分层**：全景 → 思想 → 落地 → 边界，每层必须新增信息。每条论点标 `statement_type`
   （原文主张/综合归纳/解读），后两者必带 `basis_refs`。
5. **校验**：引用可解析、数字对得上、处置由锚点反推；结果写 `gates/`。

产物：`asset/<sid>.json`（唯一真源）、`projections/`（report-v1/vault/pack，由投影器生成）、
`releases/`（不可变发布 + best.json）、`mine/`（你的书架/批注/MOC，工具永不覆盖）。

## 四条硬规则

1. **范围诚实**：`full` 要对所有有正文章节做 `read_cited`/`read_background`/`read_excluded`
   处置；`thematic` 要目标章节 100% 读，范围外逐章标 `not_read`/`inherited_unverified` 并写理由。
   只读部分却称 full，判失败。
2. **来源可核对**：结论必须回到真实锚点；不得虚构原文、页码、数字、作者结论或操作步骤。
   **不支持则留白不引**：找不到支持锚点的主张降级或不写，不硬凑引用。
3. **层次不混淆**：原文观点、综合归纳、解读分开标注；四层互不重复。
4. **证据来源诚实**：证据阶梯 `engineering` < `independent_model`（隔离模型交叉验证，
   `reader_status=model_blind`）< `external`（真人 blind）。声称 blind 却用 model_isolated 判
   critical。门禁通过只是工程通过率，不等于语义正确。

## 门禁

```bash
python -m funnelread gate <project> --source-id S001 --profile core      # 契约/引用/数字
python -m funnelread gate <project> --source-id S001 --profile standard  # +并集/置信度/契约
```

进程内纯函数，无子进程。

**只有一套界面**：摄取、视觉复核、三档门禁、发布事务、黄金集等重工具都经统一入口调用——

```bash
python -m funnelread tool list                          # 全部工具与用途
python -m funnelread tool run checks --results-dir <dir> --profile audit
python -m funnelread tool run extract-pdf <book.pdf> --output <dir>/content.raw.md
```

工具实现仍在 `funnelread/toolchain/`（收编的 0.x 引擎），但不再是第二套对外入口。

## 纯文本底层入口（需要时）

底层定界与校验同样走统一入口：`tool run prepare-book`（EPUB/HTML/TXT 同入口）、
`tool run validate`、`tool run checks --profile core|standard|audit`。
PDF/OCR/视觉复核见 `references/ingestion.md`。

## 个人项目

一个项目 = 一份要真实阅读的材料 + 全部阅读痕迹 + 你自己的批注，自包含、可整目录搬迁。
可含多个来源（同主题几本书 + 整合）。`mine/` 是你的命名空间：生成器只补模板、绝不覆盖。
布局与生命周期见 `ARCHITECTURE.md` 第五节。

## 参考文件

- `CHARTER.md` / `ARCHITECTURE.md` / `MIGRATION.md`：宗旨、架构、迁移。
- `CAPABILITIES.md`：能力地图（能做什么、从哪进入、谁来做）。
- `ROADMAP.md`：下一阶段要做什么、什么算做完。
- `references/methodology.md`：四层怎么读、证据怎么分级。
- `references/output-schema.md` / `.json`：字段与枚举的唯一真源。
- `references/reading-contract.md`：范围契约与章节处置。
- `references/chapter-brief.md` / `structure-map.md`：简报与语义切章。
- `references/multi-source.md`：多文本分类、共识与分歧。
- `references/ingestion.md` / `visual-review.md`：摄取与视觉复核。
- `references/obsidian-vault.md` / `revision-patch.md`：vault 与修订补丁。
- `references/blind-review-protocol.md`：隔离验证协议。
- `references/TROUBLESHOOTING.md` / `comparison.md`：失败排查与同类对照。

## 边界

不提供医疗、法律、金融等个性化实操建议；只忠实概括原文并提示适用边界。原文没有方法时
明确说明，不补写"应该怎么做"。图表关键数据未核对时，相关结论降级并披露。
