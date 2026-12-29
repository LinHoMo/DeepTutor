# FunnelRead（漏斗精读）

把长文本读成**可核对的知识**：每条主张回到原文锚点，每次"读过"留下机器可验证的痕迹。
不是读后感生成器，也不是通用 RAG 平台。

## 它解决什么问题

人和 AI 读长文本时，产出的往往是"读后感"：流畅、看似有理、无法核对。
FunnelRead 的存在理由只有一条——**每一个结论都能回到原文锚点**。

三条宗旨，按优先级：

1. **真实 > 流畅**。宁可承认"没读到"，不可编造"读完了"。`full` 契约的合格线永远是
   100% 有正文章节有阅读处置，不是 80% 被引用。**不支持则留白不引**。
2. **可核对 > 可复述**。引用必须解析到真实段落；证据里的数字必须出现在原文里；
   "综合归纳/解读"必须与"原文主张"分层标注。
3. **减法 > 加法**。跨章合并只做减法，不新增主张；投影只渲染不创作。

## 工具

| 工具 | 做什么 |
|---|---|
| `funnelread_init` | 建个人项目（一本书 = 一个自包含目录） |
| `funnelread_ingest` | 摄取 md/txt/html/epub/PDF → 带锚点的定界层 |
| `funnelread_run` | 读 → 合并 → 装配 → 门禁 → 发布 |
| `funnelread_gate` | 三档门禁 core / standard / audit |
| `funnelread_status` | 完成度体检：读到什么程度、哪里薄弱、下一步 |
| `funnelread_project` | 投影 report / html / vault / pack |
| `funnelread_lint` | 提交前自查（引用语法/空字段/重复 ID/OCR 残留） |
| `funnelread_ask` | 只凭资产回答；问题有歧义先澄清 |
| `funnelread_tool_list` / `funnelread_tool` | 底层 54 个工具的统一入口 |

同时注册 `funnelread` 技能（共享 SKILL.md），模型可按需加载完整方法论与协议。

## 典型流程

实际操作时请将示例中的相对路径换成项目和材料的绝对路径。

```
funnelread_init   { dir: "./我的书", title: "股票作手回忆录" }
funnelread_ingest { dir: "./我的书", book: "./book.md", source_id: "S001" }
funnelread_run    { dir: "./我的书", source_id: "S001" }
funnelread_status { dir: "./我的书", detailed: true }
```

## 不保证

- **不保证整书每页都被视觉核对**：只有登记过的页有原页观察记录。
- **不保证证据评分等于语义正确**：字面重叠 + 数字核对，同义改写/反讽可能被低估。
- **门禁通过 ≠ 语义正确**：那是工程通过率；语义正确性靠隔离验证与真人盲评的诚实声明。
- **不保证 EPUB 页码**：无印刷页码时引用只能到章节段落级。
- **不提供医疗/法律/金融实操建议**：只忠实概括原文并提示适用边界。

证据等级：`engineering`（助手初标）< `independent_model`（隔离模型交叉验证）<
`external`（真人盲评）。未经真人盲评不得声称"已验证"。

## 环境

DeepTutor 本机 Python 内核（零第三方依赖，需 Python 3.10+）。找不到解释器时插件照常加载，
工具如实报错并提示设置 `DSH_PYTHON` 指向解释器绝对路径。

PDF 正文层需要外部二进制（不随包）：文本层要 `pdftotext`，OCR 要 `pdftoppm` +
`tesseract` + `chi_sim`。缺失时明确报错，不静默降级。

## 源码

[本机运行说明](../../../README.md)
