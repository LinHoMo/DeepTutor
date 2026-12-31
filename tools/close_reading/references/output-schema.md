# 双轨输出契约

## 一、输出顺序

默认产出顺序：

1. 内容 JSON（唯一真源）：`schema_version`、论点、证据、引用、边界与行动指南。
2. `report-v1` Markdown（人类投影）：由 `funnelread/toolchain/render_report.py` 从同一 JSON 生成，不手写。
3. 质量报告：`quality/` 下的引用、证据、覆盖、结构与投影对账结果。

对话内联交付时，JSON 仍以完整代码块给出，不得只给摘要。快速版可压缩各节篇幅，但不得省略核心论点、来源引用、边界和 JSON。信息不足时仍使用相同结构，以空数组和状态字段表达缺失。

## 二、Markdown 结构

单文本与多文本的人类报告都采用 `report-v1`，由 `funnelread/toolchain/render_report.py` 从 JSON 生成；旧的手写结构仍可读，但 standard/audit 不再接受 legacy 报告：

```text
--- YAML frontmatter: funnelread_projection / source_id / asset_version / asset_sha256 ---
# 书名：漏斗精读
> [!abstract] 一句话
> [!info] 阅读边界（含 [READING-BOUNDARY] 机器行）
## 30 秒版
## 论点地图（短标题 / 主题 / 置信度）
## 主题 1｜……
### Sxxx-Axx 短标题
> [!summary] 一句话
**为什么成立**
**边界/反例**
<!-- funnelread:refs Sxxx-Axx 全部顶层锚点 -->
## 关键概念
## 落地指南
## AI 使用规则
## 边界与局限
## 审计附录（ID / 性质 / 置信度 / evidence 数 / 锚点数 / section_path）
```

报告正文只展示短标题、一句话摘要和 1–2 条代表证据；完整 `argument`、全部 evidence、引用与字段以 JSON 为准。`funnelread:refs` 是隐藏的机器行，供投影门禁核对全部 `source_refs`，人读时不可见。不要手改 `report-v1`；改 JSON 后重新渲染。

多文本报告也使用 `report-v1`（0.17.0 起）：frontmatter 的 `mode: multi`、`source_id: MULTI` 绑定多书资产哈希，正文 H3 列出 `documents[].core_arguments` 的选录论点，并保留 `funnelread:refs` 机器行；共识/分歧只作为关系段，不复制单书全量论点。Obsidian vault 另提供只读的共识/分歧关系笔记，见 `references/obsidian-vault.md`：

```text
# 漏斗精读：多文本整合
## 全景与文本清单
## 分类聚类
## 共识与互补知识
## 分歧观点对照
## 综合落地指南
## 适用边界与风险
## AI 复用结构化块
```

Markdown 中使用自然语言和列表，不堆砌长段原文。关键判断加粗，引用紧跟对应内容。

## 三、通用字段

> 枚举与必填键的权威取值见第六节（由 `references/output-schema.json` 生成）。本节正文若与第六节冲突，以 JSON 与 `validate_output.py` 的行为为准。

所有 JSON 顶层必须包含：

- `schema_version`：当前为 `1.3`；校验器兼容 `1.0` / `1.1` / `1.2` 历史资产。
- `mode`：`single` 或 `multi`。
- `metadata`：元数据与萃取状态。
- `action_guide`：行动指南数组。
- `ai_usage`：AI 使用规则对象。
- `application_boundary`：适用边界对象。
- `limitations`：局限、争议、事实风险或信息缺失数组。
- `interpretations`：额外解读数组；无解读时为空数组。

`metadata` 必须包含：

- `title`：成果标题。
- `source_ids`：全部来源编号数组。
- `text_type`：`book`、`paper`、`report`、`article`、`mixed` 或 `other`。
- `extraction_status`：`complete`、`partial` 或 `insufficient`。
- `missing_information`：缺失信息数组；无缺失时为空数组。

`metadata` 在 schema 1.3 单文本 complete 时还必须包含：

- `reading_contract`：`scope`（`full` / `thematic`）、`reading_mode`（`fresh` / `incremental` / `legacy`）、`target_chapters`、`target_themes`、`chapter_disposition_file`、`source_manifest_sha256`；`incremental` 追加 `inherited_from`。
- `citation_coverage`：`chapters_with_text`、`chapters_cited`、`cited_ratio`、`uncited_chapters`；只作诊断，不能替代章节处置。
- `reader_status`：`not_tested` / `selftest` / `model_blind` / `blind`；模型自测写 `selftest`，隔离上下文的模型交叉验证写 `model_blind`（证据等级 `independent_model`，非真人），真人盲评才写 `blind`。

`metadata` 可选字段：

- `reference_policy`：引用策略说明；使用锚点引用时说明证据可能跨相邻段落。
- `reading_coverage`：`file`、`covered_chunks`、`total_chunks`、`complete`，来自 `audit_reading.py`；这是父块加载审计，不是阅读契约。
- `extraction_budget_note`：超出 3–5 个论点基础预算时的理由。
- `argument_budget_exception`：长篇书超过默认 16 条时的例外声明，含 `approved_limit`（≤20）与 `reason`；无此声明按超预算记录。
- `coverage_mode` / `semantic_coverage`：0.11.0 旧口径，1.3 仅兼容读取；新资产改用 `reading_contract` + `citation_coverage`。旧 `full` 的 0.8 语义覆盖线不再作为合格线。
- `scope_exceptions`：`claim_scope` 的**人工确认**白名单，元素为 `{argument_id, terms, reason}`；只豁免明确解释过的范围词，不适用于非原文主张。
- `asset_version` / `supersedes` / `change_summary`：版本谱系字段；`single/` 是交付投影，原版本仍保留在 `_versions` 或 `reanalysis/vN/`。
- `visual_review`：`file`、`status`、`pages_reviewed`，来自原页视觉交叉验证记录。

`action_guide.basis` 枚举：`原文方法`、`综合归纳`、`解读`、`原文事实`、`历史案例`、`作者价值主张`。

`core_arguments[]` 字段：

- `argument_id`（1.2/1.3 必填）：`Sxxx-Axx` 形式的稳定论点 ID，例如 `S001-A04`。用于下游检索、反证定位与跨资产引用，同一资产的 ID 不得重复。
- `statement_type`（1.3 必填）：`原文主张` / `综合归纳` / `解读`。`原文主张` 才严格检查范围词是否被原文支持；`综合归纳` 与 `解读` 明确不是作者原话，必须带 `basis_refs`。
- `basis_refs`（1.3 非原文主张必填）：支撑综合归纳/解读的原文锚点，至少一个；不能只写“见上文”。
- `section_path`（1.2/1.3 必填）：部→章→节标题链，必须与 `parents.jsonl` 的 `section_path` 同源；这是论点在书内层级的显式位置。
- `confidence`（1.2/1.3 必填）：`高`、`中`、`低`。`高` 至少需要两个不同段落的 `source_refs`；只有语气确定不算高。
- `confidence_basis`（1.2/1.3 必填）：一句话说明为什么是该等级，不能只写“证据充分”。
- 可选字段：
  - `evidence_type`：`原文陈述`、`数据`、`案例`、`推理`、`权威引用`。
  - `counter_evidence`：数组，每项含 `claim`、`source_refs`，可选 `reason`。
  - `display`：可选的人类投影层，不参与证据与引用审计。`title`（≤18 字）、`summary`（≤80 字）必填；可选 `key_points`（2–4 条）、`aliases`、`tags`。报告和 Obsidian 笔记读这一层做短标题、一句话摘要与「要点」；`key_points` 存在时优先使用，缺失时从 `argument` **只在句末标点（。！？）整句拆分**（超宽整句保留，不分句、不造碎片，不新增主张）。真书建议人工写 `key_points`：每条是完整句、≤72 字、覆盖主张与关键限定，并回避证据里的 OCR 噪声句。`argument` 仍是 AI 与审计的完整主张。没有 `display.title` 时渲染器降级取 `argument` 前段，但降级结果不是正式标题。

`theme_tree[]`（1.2/1.3 单文本 complete 必填）：

- `theme`、`summary`：主题名与一句话说明；
- `chapter_ids`：该主题覆盖的 `Cxxx`；
- `argument_ids`：必须引用已定义的 `core_arguments`；
- `source_refs`：该主题的证据锚点。

`theme_tree` 是全书主题树，不是章节简报的替代；它要求每个 `core_argument` 至少被一个主题引用，避免“12 条论点平铺、没有归类”。

`consensus_lib[]` 可选字段：`independence`（`独立验证`、`共享常识`、`单一来源扩展`）、`confidence`。

`divergence_list[]` 可选字段：`classification`（`实质分歧`、`口径差异`）。

来源引用使用非空字符串数组，唯一合法格式为 `S001#C001-P0003`、`S001#C001-P0002-P0003`（区间，起止锚点都必须存在）、`S001#p.12`（PDF 物理页）或 `S001#section:章节名`。仅有段落号而无章节号的 `S001#P0003` 已被禁止：契约校验器与引用存在性校验器必须接受同一套格式。引用编号必须出现在 `metadata.source_ids` 中。

`action_guide` 每项包含：`step`、`action`、`basis`、`prerequisites`、`notes`、`source_refs`。`basis` 使用上文列出的 6 个枚举值，不局限于前 3 个。

`ai_usage` 包含 `applicable_scenarios`、`prerequisites`、`reasoning_boundaries`、`complementary_contexts`，均为字符串数组。

`application_boundary` 包含 `assumptions`、`applicable_contexts`、`excluded_contexts`、`source_refs`，均为字符串数组。

`limitations` 每项包含 `issue`、`type`、`source_refs`；`type` 仅使用「局限」「争议」「事实风险」「信息缺失」。

## 四、单文本 JSON 骨架

```json
{
  "schema_version": "1.3",
  "mode": "single",
  "metadata": {
    "title": "",
    "source_ids": ["S001"],
    "text_type": "article",
    "extraction_status": "complete",
    "missing_information": [],
    "reading_contract": {
      "scope": "thematic",
      "reading_mode": "fresh",
      "target_chapters": ["C001"],
      "target_themes": ["主题一"],
      "chapter_disposition_file": "quality/chapter-disposition.json",
      "source_manifest_sha256": "0000000000000000000000000000000000000000000000000000000000000000"
    },
    "citation_coverage": {
      "chapters_with_text": 1,
      "chapters_cited": 1,
      "cited_ratio": 1.0,
      "uncited_chapters": []
    },
    "reader_status": "not_tested"
  },
  "core_topic": {
    "question": "",
    "conclusion": "",
    "source_refs": ["S001#C001-P0001"]
  },
  "theme_tree": [
    {
      "theme": "",
      "summary": "",
      "chapter_ids": ["C001"],
      "argument_ids": ["S001-A01"],
      "source_refs": ["S001#C001-P0001"]
    }
  ],
  "logic_framework": [
    {"step": 1, "title": "", "summary": "", "source_refs": ["S001#C001-P0002"]}
  ],
  "audience": {
    "target_readers": [],
    "problems_solved": []
  },
  "core_arguments": [
    {
      "argument_id": "S001-A01",
      "argument": "",
      "statement_type": "综合归纳",
      "basis_refs": ["S001#C001-P0003"],
      "evidence": [
        {"claim": "", "source_refs": ["S001#C001-P0003"]}
      ],
      "source_refs": ["S001#C001-P0003"],
      "section_path": ["部", "章", "节"],
      "confidence": "中",
      "confidence_basis": "仅一个直接段落支持。"
    }
  ],
  "key_concepts": [
    {"term": "", "definition": "", "source_refs": ["S001#C001-P0004"]}
  ],
  "action_guide": [],
  "ai_usage": {
    "applicable_scenarios": [],
    "prerequisites": [],
    "reasoning_boundaries": [],
    "complementary_contexts": []
  },
  "application_boundary": {
    "assumptions": [],
    "applicable_contexts": [],
    "excluded_contexts": [],
    "source_refs": []
  },
  "limitations": [],
  "interpretations": []
}
```

`interpretations` 每项使用 `content` 与 `basis_refs`。正常完整文本应至少有一个核心论点；确实无法提炼时使用 `insufficient`，不得编造。

骨架只示意字段，`source_manifest_sha256` 是占位值；实际必须与 `parents.jsonl` 一致，`chapter_disposition_file` 必须存在并覆盖该资产全部章节。`thematic` 的真实资产还要在范围外章节写 `not_read` / `inherited_unverified`。

## 五、多文本 JSON 骨架

```json
{
  "schema_version": "1.3",
  "mode": "multi",
  "metadata": {
    "title": "",
    "source_ids": ["S001", "S002"],
    "text_type": "mixed",
    "extraction_status": "complete",
    "missing_information": []
  },
  "documents": [
    {
      "source_id": "S001",
      "title": "",
      "core_topic": "",
      "core_arguments": [
        {"argument_id": "S001-A01", "argument": "", "source_refs": ["S001#C001-P0002"]}
      ],
      "extraction_status": "complete"
    }
  ],
  "category_list": [
    {
      "category": "",
      "characteristics": "",
      "source_ids": ["S001"],
      "relationships": [
        {"target_category": "", "type": "互补", "rationale": ""}
      ]
    }
  ],
  "consensus_lib": [
    {
      "category": "",
      "consensus": "",
      "source_ids": ["S001", "S002"],
      "source_refs": ["S001#C001-P0003", "S002#C001-P0002"],
      "complementary_points": []
    }
  ],
  "divergence_list": [
    {
      "topic": "",
      "positions": [
        {
          "position": "",
          "source_ids": ["S001"],
          "arguments": [],
          "source_refs": ["S001#C001-P0004"]
        }
      ],
      "agreement": [],
      "context_differences": [],
      "evidence_assessment": ""
    }
  ],
  "integrated_framework": {
    "core_topic": "",
    "logic_framework": [],
    "audience": []
  },
  "action_guide": [],
  "ai_usage": {
    "applicable_scenarios": [],
    "prerequisites": [],
    "reasoning_boundaries": [],
    "complementary_contexts": []
  },
  "application_boundary": {
    "assumptions": [],
    "applicable_contexts": [],
    "excluded_contexts": [],
    "source_refs": []
  },
  "limitations": [],
  "interpretations": []
}
```

多文本模式至少包含两份文档。`documents.source_id` 必须唯一且属于总来源列表。分类、共识和分歧内的局部 `source_ids` 同样不得引用未登记来源。共识原则上应有两个及以上来源；若只有一个来源，改写为互补点或文档观点，而非共识。schema 1.3 的 `reading_contract` / `citation_coverage` / `statement_type` 目前只约束单文本资产；multi 以 `documents[].extraction_status` 披露范围，不强行套单书阅读契约。

multi 的 `documents[].core_arguments` 如果是单书资产的选录副本，必须写 `metadata.derived_from`：每个来源记录 `asset`、`asset_version`、`asset_sha256`、`argument_ids`；同时用 `metadata.selection` 说明选了几条、占单书多少条。`check_multi_binding.py` 会逐字段比对副本与单书资产，单书改版未同步即失败。0.20.0 起 multi 升级 `schema_version` 1.3 并带 `metadata.asset_version`，以 `source_id=MULTI` 进入 `finalize_release` / `best.json` 发布链；前提是选录论点字段完整（`section_path` / `confidence_basis` / `statement_type` / `basis_refs` 与单书逐字一致），否则 `check_asset_quality` 会按单书规则产生 critical。multi 仍是派生整合层，不是独立精读资产：阅读契约对其不适用（`pass=true, applicable=false`），质量口径标 `derived`。

<!-- BEGIN:SCHEMA-BLOCK（由 funnelread/toolchain/export/render_schema_doc.py 生成，勿手改） -->

## 六、契约枚举与引用格式（自动生成）

> 唯一来源是 `references/output-schema.json`。改枚举先改 JSON，再运行 `python -m funnelread tool run schema-doc`；`run_checks.py` 会用 `--check` 拦下不一致。

| 字段 | 允许取值 |
|---|---|
| `mode` | `single`、`multi` |
| `metadata.text_type` | `book`、`paper`、`report`、`article`、`mixed`、`other` |
| `metadata.extraction_status` | `complete`、`partial`、`unknown`、`insufficient` |
| `action_guide[].basis` | `原文方法`、`综合归纳`、`解读`、`原文事实`、`历史案例`、`作者价值主张` |
| `limitations[].type` | `局限`、`争议`、`事实风险`、`信息缺失` |
| `category_list[].relationships[].type` | `互补`、`对立`、`并列` |
| `confidence` | `高`、`中`、`低` |
| `evidence_type` | `原文陈述`、`数据`、`案例`、`推理`、`权威引用` |
| `consensus_lib[].independence` | `独立验证`、`共享常识`、`单一来源扩展` |
| `metadata.reading_contract.scope` | `full`、`thematic` |
| `metadata.reading_contract.reading_mode` | `fresh`、`incremental`、`legacy` |
| `chapter_disposition[].status` | `read_cited`、`read_background`、`read_excluded`、`not_read`、`inherited_unverified`、`empty` |
| `core_arguments[].statement_type` | `原文主张`、`综合归纳`、`解读` |
| `core_arguments[].verifiability` | `confirmed`、`unverifiable` |
| `metadata.reader_status` | `not_tested`、`selftest`、`model_blind`、`blind` |

引用格式（正则同样来自 JSON 的 `patterns.source_ref`）：

| 形式 | 含义 |
|---|---|
| `Sxxx#Cxxx-Pxxxx` | 章节内单个段落 |
| `Sxxx#Cxxx-Pxxxx-Pxxxx 或 ~` | 段落区间，起止锚点都必须存在 |
| `Sxxx#p.N` | PDF 物理页，可写 p.12-14 |
| `Sxxx#section:章节名` | 章节锚点，无需段落号 |

必填键分组（`required_keys`）：`root`、`metadata`、`metadata.reading_coverage`、`metadata.reading_contract`、`metadata.citation_coverage`、`metadata.visual_review`、`action_guide[]`、`ai_usage`、`application_boundary`、`limitations[]`、`interpretations[]`、`core_topic`、`logic_framework[]`、`audience`、`core_arguments[]`、`core_arguments_1_3[]`、`core_arguments[].evidence[]`、`counter_evidence[]`、`theme_tree[]`、`key_concepts[]`、`single.root`、`multi.root`、`documents[]`、`category_list[]`、`category_list[].relationships[]`、`consensus_lib[]`、`divergence_list[]`、`divergence_list[].positions[]`、`integrated_framework`。分组内容以 JSON 为准，校验器逐组读取。

<!-- END:SCHEMA-BLOCK -->
