# FunnelRead 能力地图

> **这份文档回答一个问题：项目现在能做什么、从哪里进入、哪些是自动的、哪些要人判断。**
> 宗旨见 [CHARTER.md](CHARTER.md)，架构见 [ARCHITECTURE.md](ARCHITECTURE.md)。
> 本文件是能力清单的**唯一**位置；其他文档只引用，不重复列举。

## 一、一张图看全貌

```
输入材料                FunnelRead 做什么                        产出
─────────────────────────────────────────────────────────────────────────
书籍 / 论文            ┌─ 定界：切章段、赋锚点 ─┐
报告 / 长文    ──────▶ │                         │ ──▶  asset/<sid>.json   （唯一真源）
PDF / 扫描件           │  阅读：逐章萃取 claim   │      projections/        （报告/vault/能力包）
EPUB / HTML            │  合并：跨章聚类（减法） │      releases/           （不可变快照）
TXT / Markdown         │  装配：schema 1.3 资产  │      gates/              （门禁记录）
                       │  校验：确定性门禁       │      mine/               （你的批注，永不覆盖）
                       └─────────────────────────┘
```

**三个角色**：机器做可判定的（定界/校验/投影），执行体做语义的（阅读），人做价值判断（范围/取舍）。

## 一之二、两种交付形态

| 形态 | 入口 | 依赖 | 适用 |
|---|---|---|---|
| **完整版** | `pip install .` → `funnelread` | Python 3.10+ | 长期维护、批量、需机器门禁 |
| **便携版** | `skills/funnelread/SKILL.md` | **无** | 任何 Agent，单次精读，快速验证 |

便携版保留方法论内核（范围契约、锚点、性质分层、反编造、注入防护），
放弃机器门禁与投影器。自检：`python skills/funnelread/selfcheck.py`。

## 二、能力清单（按使用频率与依赖顺序）

### A. 日常精读（不需要外部二进制，纯 Python）

| 能力 | 入口 | 说明 |
|---|---|---|
| 建项目 | `funnelread init` | 一本书一个自包含目录，可整目录搬迁 |
| 摄取纯文本 | `funnelread ingest` | md/txt/html/epub → 章段锚点 |
| 底层定界 | `tool run prepare-book` | 直接调定界器（EPUB/HTML/TXT 同入口） |
| 阅读 | `funnelread run` | 默认确定性基线；`--reader builtin:cli_llm\|manual` 或 `module:function` |
| 增量重读 | `funnelread run --only-chapters C025 C026` | 只重读指定章，其余简报保留 |
| 补丁修订 | `funnelread revise --patch p.json [--release]` | 应用→锚点校验→门禁→（可选）发版 |
| 门禁 | `funnelread gate` | core / standard / audit 三档，进程内 |
| 投影 | `funnelread project` | report-v1 / vault / pack |
| 体检 | `funnelread status` | 各层是否存在、个人层文件 |
| 收编旧数据 | `funnelread adopt` | 0.x 类别目录 → 项目，零字节改动 |
| 多书整合 | `funnelread merge-books --sources S001 S002` | 生成 multi 骨架（只做减法） |
| 完成度报告 | `funnelread status --detailed` | 一页纸：读到什么程度、哪里薄弱、下一步 |
| 读者验证 | `funnelread ask` | 只凭资产回答；问题有歧义先澄清，不硬答 |
| lint 预检 | `funnelread lint` | 提交前自查：引用语法/空字段/重复 ID/OCR 残留，零成本 |
| 证据三态处置 | `funnelread audit-evidence` | 确认/改指/待核：锚点选错自动修复，找不到支持必须人工核 |
| 多书零新增检查 | `funnelread audit-multi` | 逐条验证 multi 论点是否逐字来自单书（多文档幻觉高危区） |
| 多源对比 | `funnelread merge-books --sources A B C ...` | 2–N 个来源；来源越多每源选得越少，总论点有上限 |
| 成本预估 | `funnelread estimate` | 跑之前看 token/耗时/费用，按模型族 + 实测自校准 |
| 进度流 | `funnelread run`（默认显示） | 逐章推送进度，单章失败不毁整本；`--quiet` 关闭 |

### B. 阅读执行体（三选一，可互换）

| 执行体 | 入口 | 需要什么 |
|---|---|---|
| 确定性基线 | `--reader builtin:deterministic` | 无（零模型） |

前言类章节（版权页/序/目录等）默认跳过，`--include-front-matter` 才读。
| 兼容端点 LLM | `--reader builtin:cli_llm` | `project.json` 的 `reader.cli_llm` + 环境变量密钥 |
| 文件往返 | `--reader builtin:manual` | 无（草稿在 `reading/<sid>/manual/`，你或任意 AI 改写） |
| 自定义回调 | `--reader module:function` | 一个 `runner(prompt) -> dict` 可调用对象 |
| 人类批注 | `--reader human --worksheet f.md` | 批注工作表（`### claim \| ...` + `refs:`） |

**密钥只从环境变量读**，不写进 `project.json`（项目可分享/备份）。

### C. 扫描件与 PDF（需要外部二进制）

| 能力 | 工具 | 外部依赖 |
|---|---|---|
| PDF 正文层 | `tool run extract-pdf` | poppler `pdftotext` |
| 整书断点续跑 | `tool run extract-pdf-resume` | 同上 |
| OCR | `tool run extract-pdf --backend ocr` | `pdftoppm` + `tesseract` + 语言包 |
| 版面模型 | `tool run extract-pdf --backend docling` | `pip install docling`（体积大） |
| 页渲染 | `tool run render-pages` | `pdftoppm` |
| OCR 清洗 | `tool run clean-ocr` / `strip-footer` / `reflow-text` / `restore-pages` | 无 |
| 前置层 | `tool run split-frontmatter` / `check-frontmatter` | 无 |
| 标题校验 | `tool run validate-headings` | 无 |
| 批量修正文 | `tool run apply-text-rules` | 无 |
| 引擎对比 | `tool run compare-engines` | 多后端 |
| OCR 审计 | `tool run audit-ocr` | 无 |

### D. 视觉复核（模型识图交叉验证原页）

| 能力 | 工具 | 说明 |
|---|---|---|
| 生成待核队列 | `tool run visual-queue` | 按页产出队列 |
| 落成修正 | `tool run visual-apply` | 派生层记录，**原始 OCR 永不覆盖** |
| 覆盖统计 | `tool run visual-coverage` | `pages_reviewed / total_pages` |
| provenance | `tool run record-provenance` | 记录后端与可复现性 |

### E. 校验与门禁（15 项）

| 能力 | 工具 |
|---|---|
| schema 结构 | `tool run validate` |
| 引用存在性 | `tool run verify-refs`（R3 起失败锚点进隔离区 `anchor-quarantine.json` 只增不减） |
| 证据相关性 + 数字 | `tool run verify-evidence`（R3 起报告含论点级引用精确率 `citation_precision`） |
| 资产质量 | `tool run check-quality` |
| 阅读契约 | `tool run check-contract` |
| report-v1 对账 | `tool run check-report` |
| 最佳版本指针 | `tool run check-best` |
| 证据等级阶梯 | `tool run check-evidence-src` |
| 多书派生绑定 | `tool run check-multi` |
| 投影泄漏检测 | `tool run check-leak`（R3：人读字段不得含内部字段名） |
| 阅读覆盖审计 | `tool run audit-reading` |
| 分块体检 | `tool run inspect-chunks` |
| 资产评测 | `tool run evaluate-assets` |
| 版本比较 | `tool run compare-assets` |
| 切法比较 | `tool run compare-chunks` |
| 补证据锚点 | `tool run enrich-refs` | 为已有证据补多段锚点（不新造引用） |
| 补 section_path | `tool run enrich-section` | 补齐部→章→节标题链 |
| 三档套件 | `tool run checks --profile core\|standard\|audit` |

### F. 投影与发布

| 能力 | 工具 |
|---|---|
| 人读报告 | `tool run report`（report-v1） |
| 分享用 HTML | `funnelread project --only html` | 单文件、零外部依赖、手机可读、四色置信度 |
| Obsidian 知识库 | `tool run vault` + `check-vault` |
| 能力包 | `tool run pack` + `check-pack` + `route-pack` |
| 发布事务 | `tool run finalize`（快照 + best 指针） |
| 补丁修订 | `tool run revise` |
| 版本迁移 | `tool run migrate-asset` / `upgrade-1-3` |
| 黄金集 | `tool run golden-make` / `golden-eval` |
| 段落检索 | `tool run ask` |

### G. 治理与维护

| 能力 | 工具 |
|---|---|
| 摄取阶段 DAG | `tool run pipeline`（可续跑） |
| 夹具回归 | `tool run fixture-regress` |
| 核心包打包 | `tool run core-bundle` |
| 文档受管块 | `tool run schema-doc` / `status-doc` |

## 三、能力与角色的分工（什么不能自动化）

| 环节 | 谁做 | 为什么 |
|---|---|---|
| 切章分段 | 机器 | 可判定：连续覆盖、不重叠 |
| 读一章写 claim | **执行体** | 需要理解语义 |
| 跨章聚类 | 机器（Jaccard）+ 执行体复核 | 机器做可判定的相似度，人/模型确认立场 |
| 判断"这句是不是作者原话" | **执行体 + 人** | 门禁只能查锚点存在，查不了语义 |
| 引用是否存在 | 机器 | 可判定 |
| 数字是否对得上 | 机器 | 可判定 |
| 读没读过某章 | 机器（锚点反推） | 可判定：标了 read_cited 就必须有引用 |
| 范围定多大 | **人** | 价值判断 |
| 语义是否正确 | **人**（或隔离模型交叉验证） | 门禁通过只是工程通过率 |

## 四、当前真实状态

| 项 | 值 |
|---|---|
| 产品版本 | 0.25.0（单一真源 `pyproject.toml`） |
| 架构版本 | 2.0.0 |
| 内核代码 | 3,129 行（core/engine/readers/projects/projections） |
| 收编引擎 | 14,874 行（toolchain，实现层） |
| 工具数 | 53（全部经统一入口可运行） |
| 测试 | 460 项通过 |
| 真书验证 | investing 23/23、classics 19/19（audit 档） |
| 已收编项目 | 2 个（投资 2 本、古籍 1 本），字节零改动 |
| 锚点保真 | 三本真书锚点集合与标记集合完全相等（1499/271/45） |

## 五、已知边界（不承诺什么）

- **不保证整书每页都被视觉核对**：只有登记过的页有原页观察记录。
- **不保证前置层与正文同源**：封面/版权/目录单独成文件，只保证可由 raw 重建。
- **不保证证据评分等于语义正确**：字面重叠 + 数字核对，同义改写/反讽/否定可能被低估。
- **不保证 docling 与人工 vision 层等价**：docling 是后续书的可复现后端。
- **不保证 EPUB 页码**：无印刷页码，`page_attribution=not_applicable`。
- **门禁通过 ≠ 语义正确**：工程通过率，语义正确性靠隔离验证与真人盲评的诚实声明。
