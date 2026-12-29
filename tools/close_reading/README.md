# DeepTutor 本机精读工具

FunnelRead 当前版本 `0.27.1`，采用 [MIT 许可](LICENSE)。每条主张保留原文锚点，每章记录阅读进度，支持按章重读和多种报告格式。

## 从 DeepTutor 目录试读一份样例

在 PowerShell 中运行以下命令。每次试读使用单独的临时项目，最后一条命令显示进度。

```powershell
$py = (Resolve-Path ./.venv/Scripts/python.exe).Path
$book = Join-Path $env:TEMP ([guid]::NewGuid().ToString())
Set-Location tools/close_reading
& $py -m funnelread init $book --title "精读样例"
& $py -m funnelread ingest $book ./tests/fixtures/plain-text/book.md --source-id S900
& $py -m funnelread run $book --source-id S900
& $py -m funnelread project $book --source-id S900 --only report html
& $py -m funnelread status $book --detailed
```

下文的 `python` 也可以写成 `& $py`。个人项目和能力包放在 DeepTutor 的 `data/close_reading/`，在命令行或 DSH 中传入项目绝对路径。参见 [迁移说明](MIGRATION.md) 和 [DSH 插件说明](plugins/dsh/README.md)。

`run` 默认用确定性执行体（零模型基线，验证流程可跑通）。要**真实精读**，注入一个
runner 回调即可，内核与门禁零改动：

```python
from funnelread.projects import load_project
from funnelread.readers import AgentReader
from funnelread.engine.session import ReadingSession

def my_runner(prompt: dict) -> dict:
    # 把 prompt 交给任意 LLM / agent harness，返回结构化结果
    ...

session = ReadingSession(load_project("./我的书"), AgentReader(my_runner), "S001")
session.read()                    # 逐章精读，可中断续读
asset = session.assemble(session.merge())
reports = session.gate("standard")
```

**不写代码也能用真实精读**：

```bash
# 兼容端点（在 project.json 的 reader.cli_llm 配置 base_url/model，密钥走环境变量）
python -m funnelread run ./我的书 --source-id S001 --reader builtin:cli_llm

# 文件往返（离线可用：prompt 与草稿落在 reading/<sid>/manual/，你或任意 AI 改写后重跑）
python -m funnelread run ./我的书 --source-id S001 --reader builtin:manual
```

也可以由人来读：`HumanReader(批注工作表)` 把 `### claim | 主张` + `refs:` 导入为合法简报。
**五种执行体可以互换**——这是 2.0 最重要的解耦点。

维护大书与修订：

```bash
# 只重读指定章（其余简报保留）
python -m funnelread run ./我的书 --source-id S001 --only-chapters C025 C026

# 补丁修订：应用→锚点校验→门禁→（--release 才发版）
python -m funnelread revise ./我的书 --source-id S001 --patch patch.json --release

# 多书整合（只做减法，论点逐字来自单书）
python -m funnelread merge-books ./项目 --sources S001 S002 --title "两书整合"

# 一页纸完成度：读到什么程度、哪里薄弱、下一步
python -m funnelread status ./我的书 --detailed
```

## 文档地图

| 你想知道 | 看这里 |
|---|---|
| 这个项目为什么存在、什么不变 | [CHARTER.md](CHARTER.md) |
| 这套读法的依据（艾德勒 15 条规则） | [METHODOLOGY.md](METHODOLOGY.md) |
| **真实产出示例**（公版书端到端） | [examples/s003-huozhlie/](examples/s003-huozhlie/README.md) |
| **便携 Agent Skill**（零依赖，任何 Agent 可装） | [skills/funnelread/](skills/funnelread/README.md) |
| 项目能做什么、从哪进入 | **[CAPABILITIES.md](CAPABILITIES.md)** ← 能力总览 |
| 架构怎么分层、怎么解耦 | [ARCHITECTURE.md](ARCHITECTURE.md) |
| 本机目录与项目迁移 | [MIGRATION.md](MIGRATION.md) |
| 升级与自检 | [ROADMAP.md](ROADMAP.md) |
| 作为**读者**怎么用 vault | [READING-GUIDE.md](READING-GUIDE.md) |
| 作为 **AI 技能**怎么装载 | [SKILL.md](SKILL.md) |
| 字段与枚举的唯一真源 | [references/output-schema.json](references/output-schema.json) |
| 出错了 | [references/TROUBLESHOOTING.md](references/TROUBLESHOOTING.md) |

## 项目结构

```
tools/close_reading/
  CHARTER.md  ARCHITECTURE.md  CAPABILITIES.md  MIGRATION.md  ROADMAP.md
  SKILL.md               # AI 技能装载入口（薄协议说明）
  READING-GUIDE.md       # 人读入口
  funnelread/            # 产品本体（可 import 的库 + CLI）
    core/                #   知识内核：锚点/引用/契约/资产/定界/门禁/存储（纯函数）
    engine/              #   阅读编排：ReadingPort、切批、续读、聚类、处置反推、装配
    readers/             #   执行体：Agent / Deterministic / Human（可插拔）
    projects/            #   个人项目：身份、布局、mine/ 保护、收编
    projections/         #   投影：report-v1 / vault / pack
    toolchain/           #   实现层：摄取/视觉/校验/发布等 54 个工具
  references/            # 方法、摄取、契约、视觉复核、排查（按需读）
  plugins/dsh/           # 本机 DSH 插件
  tests/                 # 625 项测试 + 跨文体夹具
  skills/funnelread/     # 便携技能与参考资料
```

## 常用命令

```bash
# 门禁三档
python -m funnelread gate <project> --source-id S001 --profile core      # 契约/引用/数字
python -m funnelread gate <project> --source-id S001 --profile standard  # +并集/置信度
python -m funnelread tool run checks --results-dir <dir> --profile audit # 全套审计

# 全部工具（54 个）
python -m funnelread tool list
python -m funnelread tool run extract-pdf <book.pdf> --output <dir>/content.raw.md
python -m funnelread tool run vault --results-dir <dir>

# 验证深度：证据三态处置 + 多书零新增检查
python -m funnelread audit-evidence ./项目 --source-id S001
python -m funnelread audit-multi ./项目

# 收编已有的 0.x 类别目录（零字节改动）
python -m funnelread adopt <旧项目目录> --title "投资交易精读"
```

## 扫描件与 PDF

PDF 正文层需要外部二进制（不随 pip 安装，缺失时会明确报错而不是静默降级）：

| 后端 | 命令 | 需要 |
|---|---|---|
| 文本层 | `tool run extract-pdf --backend text` | poppler `pdftotext` |
| OCR | `tool run extract-pdf --backend ocr` | `pdftoppm` + `tesseract` + `chi_sim` |
| 版面模型 | `tool run extract-pdf --backend docling` | `pip install docling`（体积大） |
| 整书续跑 | `tool run extract-pdf-resume` | 同上 |

视觉复核、页号归属、provenance 与断点续跑的完整流程见
[references/ingestion.md](references/ingestion.md) 与 [references/visual-review.md](references/visual-review.md)。

## 个人项目

一个项目 = 一份要真实阅读的材料（或同主题几本）+ 全部阅读痕迹 + 你自己的批注。
**自包含、可整目录搬迁**，无环境变量、无仓库路径依赖。

```
<project>/
  project.json      # 身份与状态（状态字段可手改）
  sources/          # 原始材料 + sha256 登记
  extracted/<sid>/  # 定界层（content/parents/children/manifest/quality）
  reading/<sid>/    # 简报、进度、章节处置（可续读）
  asset/<sid>.json  # 知识真源
  gates/  releases/  projections/
  mine/             # 你的书架/批注/MOC —— 工具只补模板，绝不覆盖
  .funnelread/      # 内容寻址存储（同字节只存一份）
```

## 安装

**两种形态**：

```bash
# 完整版：Python 包（含机器门禁、增量重读、多端投影）
pip install .

# 便携版：Agent Skill（零运行时依赖，任何读 SKILL.md 的 Agent 可用）
cp -r skills/funnelread ~/.claude/skills/funnelread
```

零必需依赖（核心路径纯 Python 3.10+）；`parse` extras 用于 EPUB/HTML 摄取，
`docling` extras 用于版面模型后端。安装后 `funnelread --help` 立即可用。

## 质量门槛

- **单元测试**：`python -m unittest discover -s tests -p 'test_*.py'`，625 项。
- **三档门禁**：core（契约/引用/数字）→ standard（+并集/置信度/报告一致性/vault）→
  audit（+前置层/视觉/能力包/最佳指针/夹具回归）。
- **证据阶梯**：`engineering`（助手初标）< `independent_model`（隔离模型交叉验证）<
  `external`（真人）。声称 blind 却用 model_isolated 记录判 critical。
- **发布事务**：`finalize_release.py` 写不可变快照，`best.json` 只能由它原子更新。

具体数字以各档 `checks-summary.json` 为准，不把某次实测数当固定常量。

## 边界与不保证

- **不保证整书每页都被视觉核对**：只有登记过的页有原页观察记录。
- **不保证前置层与正文同源**：封面/版权/目录单独成文件，只保证可由 raw 重建。
- **不保证证据评分等于语义正确**：字面重叠 + 数字核对，同义改写/反讽可能被低估。
- **不保证 docling 与人工 vision 层等价**：docling 是后续书的可复现后端。
- **不保证 EPUB 页码**：无印刷页码，引用只能到章节段落级。
- **门禁通过 ≠ 语义正确**：那是工程通过率；语义正确性靠隔离验证与真人盲评的诚实声明。
- **不提供医疗/法律/金融实操建议**：只忠实概括原文并提示适用边界。

完整能力清单与分工表见 [CAPABILITIES.md](CAPABILITIES.md)。

<!-- STATUS-BEGIN (generated by funnelread/toolchain/export/render_status_doc.py) -->
当前状态（由 `funnelread/toolchain/export/render_status_doc.py` 生成，请勿手改）：
- 版本：0.27.1
- 核心入口：18 个
- 测试文件：63 个
- 核心包文件数：69
- 门禁档位：core / standard / audit，具体项数见各档 `checks-summary.json`（随资产布局变化，非固定常量）。
<!-- STATUS-END -->
