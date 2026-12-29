# scripts 索引

按用途分组。除标注「一次性迁移」外，其余都可重复运行（写入类脚本自带幂等或前置校验）。
路径一律相对 `funnelread/toolchain/`：`ingest/` 摄取与正文层，`core/` 标准化与校验，`export/` 交付与能力包，
`lib/` 共用库，根目录三个脚本是人类阅读层投影。

## 常规流程（按执行顺序）

| 脚本 | 作用 | 关键约束 |
|---|---|---|
| `ingest/extract_pdf.py` | PDF → Markdown | `text`/`ocr`/`docling`/`vision` 四后端；`auto` 每页中位字符 < 40 判扫描件；不可用时退出码 2 且**不写正文**（OCR 报错/缺语言包/渲染失败/全空一律失败，不静默降级）；必写 `--report` provenance |
| `ingest/extract_pdf_resumable.py` | 分页段提取 + 断点续跑 | 已完成段须**参数指纹一致**（PDF sha256 + backend + OCR 参数 + 页范围）才跳过；只拼接本次规划的分段；缺页只报告；`--pages/--max-chunks` 可先冒烟 |
| `ingest/clean_ocr_markdown.py` | 清页眉/页码/目录残留 | 不改段落文字 |
| `ingest/reflow_wrapped_text.py` | 合并段内折行 | 只合并不拆段，段落数必须不变 |
| `ingest/strip_footer_noise.py` | 删读进正文的印刷页码 | 双条件（页尾三位数 + 与页号偏移吻合）；报告 append-only |
| `ingest/restore_page_markers.py` | 把页标记补回已清洗/已修正的正文层 | 不改一个字；按参考层逐段对齐，对不齐就报缺口 |
| `ingest/split_frontmatter.py` | 从 raw 重建前置层（封面/版权/目录/序） | 取页范围与纠错规则都显式传入；规则带 `expected`；`--check` 与现有文件比对 |
| `ingest/check_frontmatter.py` | 前置层可重建性校验 | 每个来源都必须有 `content.raw.md` + `frontmatter-rules.json`，重建不一致即失败 |
| `ingest/visual_coverage.py` | 视觉复核覆盖率 | 队列状态按观察记录回写；`state=partial` 必须写进 note；高优先级 pending 退出码 2 |
| `ingest/apply_text_rules.py` | 批量纠正系统性误读 | 每条规则带 `expected`，数量不符整体失败不写入 |
| `ingest/record_provenance.py` | 给不可复现的正文层登记诚实口径 | 只记已知事实与缺口，不猜模型名/DPI/提示词；`reproducible=false` 必须留缺口清单 |
| `ingest/compare_engines.py` | 多引擎逐页对比人工真值 | CER/数字召回/长度比都是代理指标；真值须人工核对过 |
| `core/prepare_book.py` | 标准化与分块 | `--origin` 保留来源链；`--extraction-report` 写 `manifest.extraction` |
| `ingest/audit_ocr_anomalies.py` | 生成可疑段候选 | 只出候选，必须回原页核对 |
| `ingest/build_visual_queue.py` / `ingest/render_pages.py` | 视觉复核队列与原页渲染 | 队列按可疑度排序，渲染图进 `visual-pages/` |
| `ingest/apply_visual_corrections.py` | 视觉修正落盘 | `--in-place` 才写回证据基座，否则只生成派生层 |
| `core/audit_reading.py` | 文本加载审计 | 加载覆盖 ≠ 理解覆盖 |
| `core/inspect_chunks.py` | 硬切与短章、块尾分类、section_path 缺失 | 计数需分类才能判断；缺 `section_path` 直接判失败 |
| `core/enrich_section_path.py` | 给已有块补标题层级链 | 只加字段，不动 `chunk_id` / `source_refs`；幂等；**默认 dry-run，`--apply` 才写**，写前备份 + 原子替换 |
| `core/compare_chunk_profiles.py` | 同一本书多个块大小的 A/B 指标 | 只在内存重切，不改产物；覆盖率必须 1.0 |
| `core/verify_evidence.py` | 证据相关性初筛 | `--max-low-rate` 门禁，默认 0.2 |
| `core/verify_refs.py` | 引用存在性 | 支持区间与页码引用 |
| `core/check_asset_quality.py` | 引用并集/置信度/范围词/章节处置诊断/去重/主题 | 硬问题失败；范围词与主题问题写 review report；非原文主张跳过范围词 |
| `core/check_reading_contract.py` | 阅读契约与章节处置 | `full` 不得 `not_read`/`inherited_unverified`；`thematic` 目标章节必须已读；校验源哈希与 `citation_coverage` 复算；输出 `quality/reading-contract.json` |
| `core/check_evidence_provenance.py` | 质量信号的证据来源核对 | 黄金集 grading、盲评/交叉验证记录、`reader_status` 一致性；阻止自证闭环，`model_blind` 仍不等于真人盲评 |
| `core/check_multi_binding.py` | multi 派生层与单书资产的绑定 | `documents[].core_arguments` 必须是单书资产的选录副本，不得独立生成 |
| `core/check_report_consistency.py` | Markdown 与 JSON 结构对账 | 数量不一致失败；引用漂移默认只记录，`--strict-refs` 阻断 |
| `core/check_best_pointer.py` | `best.json` 指针校验 | 交付/快照/release manifest SHA256 必须一致；无 best.json 视为不适用 |
| `core/compare_assets.py` | 新旧版本择优 | 论点/章节/evidence 并集不得下降，相似度不得上升 |
| `export/revise_asset.py` | 补丁式修订 | 读 base + parents；只产 candidate，默认不覆盖，置信度只给建议 |
| `export/finalize_release.py` | 发布事务 | 校验资产/Markdown/quality/source，写 `releases/<source>/<version>.json`；只有 `--promote` 才更新 `best.json` |
| `export/upgrade_asset_1_3.py` | 1.2→1.3 迁移 | 论点性质必须 `--statement-map`；未读章节不自动标已读 |
| `core/validate_output.py` | JSON 契约校验 | 取值全部来自 `references/output-schema.json`，不在代码里重复枚举 |
| `export/render_schema_doc.py` | 生成/校验契约文档枚举段 | `--check` 不一致即失败，已接入 `run_checks.py` |
| `ingest/validate_headings.py` | 标题层级校验 | 单跳级即失败 |
| `core/evaluate_assets.py` | 客观代理指标 | 只报代理指标，不预测理解质量 |
| `export/run_checks.py` | 一键全链路 | 跑前快照 `quality/`；末项 `structural_gate` 校验来源与提取记录 |

## 人类阅读层（投影，不是第二真源）

| 脚本 | 作用 | 关键约束 |
|---|---|---|
| `render_report.py` | JSON 资产 → 人先读的报告 Markdown | JSON 仍是唯一真源；只投影，不新增结论 |
| `render_vault.py` | JSON 资产 → Obsidian vault | 每书/主题/论点/概念/动作各一笔记；导航层，不复制原文当第二来源 |
| `check_vault.py` | vault 校验 | manifest schema/generator/category、源资产 SHA256（重写后 vault 即陈旧）、笔记数量与 manifest 一致、wikilink 可解析、best 指针哈希 |

## 能力包与检索（export）

| 脚本 | 作用 | 关键约束 |
|---|---|---|
| `export/build_pack.py` | `capabilities.json` → 可安装能力包 | 单一真源是 JSON；`SKILL.md`/卡片/`INDEX.md` 都是生成物；索引标题与选书规则由 category 和实际书目生成 |
| `export/check_pack.py` | 能力包校验 | 必填字段、锚点可解析、原文整段重叠、路由体积、资产绑定哈希与论点覆盖 |
| `export/route_pack.py` | 确定性卡片路由（不调模型） | 汉字二元组 + IDF 打分；命中边界词直接拒答；`--evaluate` 跑触发用例 |
| `export/ask.py` | 语料段落级检索 | SQLite FTS5 索引 `content*.md`；回答必须带稳定锚点 |
| `export/pipeline.py` | 单书提取流程的阶段 DAG | 阶段声明输入/输出/命令并记产物 sha256；`--status` 判陈旧、`--resume` 只补未完成；`chunk` 属破坏性阶段，产物已存在须 `--force` |
| `export/build_core_bundle.py` | 按 `core-package.json` 打核心包 | 只含 core，不含 ingest/export；打包清单以 `core-package.json` 为准 |
| `export/render_status_doc.py` | 生成文档「当前状态」受管块 | `STATUS-BEGIN/END` 区间内数字由脚本唯一生成；`test_version_sync` 校验一致 |

## 回归与黄金集（每次 CI 都跑）

| 脚本 | 作用 | 关键约束 |
|---|---|---|
| `export/run_fixture_regression.py` | 跨文体夹具回归（paper/report/gb18030 TXT/文字层 PDF） | **每次 CI 都跑**（`.github/workflows/checks.yml` 的 unit job），也被 `run_checks.py` 调用（`--skip-regression` 可跳过）；产物写被忽略的 `tests/fixtures/out/`；缺 `pdflatex`/`pdftotext` 时 PDF 那一项记 skipped，其余照跑 |
| `export/make_golden_set.py` | 生成待标注的证据引述评审表 | 输出 `tests/golden/claims-golden.json`，label 留空待人工/助手标注 |
| `export/evaluate_golden.py` | 用已标注黄金集评估 `verify_evidence` | 报一致率与误伤/放水，不把代理指标当理解质量 |

## 库（被其他脚本 import，不单独运行）

| 模块 | 作用 |
|---|---|
| `lib/blocks.py` | 页标记/段标记/章节边界/页归属的唯一定义；`split_pages`、`tail_page`、`iter_blocks`、`load_paragraphs` |
| `lib/reports.py` | `write_json`（内容变化才归档旧版到 `history/`）、`snapshot`、`history_labels` |
| `lib/source_registry.py` | 按 `source_id` 从 manifest 解析提取目录，禁止硬编码目录名 |
| `lib/schema.py` | 输出契约的唯一读取入口：枚举、必填键组、引用正则都来自 `references/output-schema.json` |
| `lib/asset_metrics.py` | 资产指标复算：论点/主题/引用并集/`citation_coverage`/论点性质/置信度/相似度/层级深度 |
| `lib/reading_contract.py` | 阅读契约校验：章节枚举、处置状态、目标章节/主题、源 manifest 哈希、引用覆盖复算 |
| `lib/reading_view.py` | 人类阅读视图投影：清掉提取层痕迹（页码标记、残缺引号），不改审计真源 |
| `lib/textrules.py` | 带 `expected` 断言的规则替换唯一实现（`apply_text_rules.py` 与 `split_frontmatter.py` 共用） |
| `lib/sections.py` | 标题层级路径唯一实现：`iter_sections`、`path_by_chapter`、`as_text` |
| `lib/structure.py` | 模型提出的章节映射校验：段落恰好覆盖一次、章节连续、标题与层级显式 |
| `lib/briefs.py` | 章节 brief（`briefs/<chapter>.json`）校验，不动 1.1 资产契约 |

## 一次性迁移（做完即可不再运行）

| 脚本 | 用途 |
|---|---|
| `core/enrich_assets.py` | 给既有资产补审计元数据、证据等级、页码锚点与整合标签。**只对 S001/S002 核对过的一次性脚本**：必须 `--source-id S001\|S002`，默认 dry-run，`--apply` 才写且写前 `.bak` 备份；其它书直接拒绝。已从核心包白名单 `exclude` |
| `core/enrich_evidence_refs.py` | 为已有证据补多段锚点，不新造引用。默认 dry-run，`--apply` 才写且备份；重叠阈值不得低于门禁常量 0.15，**不得用于让低分证据过门禁** |
| `export/migrate_asset.py` | 确定性 schema 迁移：1.0→1.1 补 `argument_id`；1.1→1.2 补 theme_tree/section_path/confidence_basis（主题归并是语义判断，必须 `--theme-map`，否则只输出模板并退出 2）。`--in-place` 先留 `.bak` 再原子替换 |

迁移脚本保留是为了「从旧资产重建」时可复现，不要把它们串进新书流程。
