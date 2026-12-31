# 章节简报（可选中间层）

章节简报是精读流程的中间产物，用来避免“读完全书才第一次动笔”。它按章记录可合并的知识单元，供跨章去重、冲突处理和四层收敛使用；它**不是**全书资产，也不进入 1.1 资产契约。

## 文件位置

```
<results_dir>/briefs/<chapter_id>.json
```

`chapter_id` 形如 `S002#C011`。一章一份，不把多章塞进一个文件。

## 契约

唯一真源是 `references/chapter-brief-schema.json`。核心字段：

| 字段 | 含义 |
|---|---|
| `chapter_id` / `source_id` | 章编号与来源编号，前缀必须一致 |
| `section_path` | 部 → 章 → 节标题链 |
| `status` | `complete` / `partial` / `insufficient` |
| `coverage` | 本章段落总数、已覆盖数、段落引用与是否完整 |
| `themes` | 本章主题分组，`claim_ids` 指向本章 claims |
| `claims` | 论点、证据类型、证据摘要、引用、置信度、反证 |
| `actions` | 可执行动作、依据、前置条件、注意事项 |
| `boundaries` | 局限、争议、事实风险、信息缺失 |
| `open_questions` | 原文未回答但影响理解的问题 |

## 校验

```bash
# 只校验结构
python -m funnelread tool run validate --brief <results_dir>/briefs/S002#C011.json

# 结构 + 引用存在性 + 段落总数对账
python -m funnelread tool run validate --brief <results_dir>/briefs/S002#C011.json \
  --results-dir <results_dir>
```

`--results-dir` 会核对：

- 每条 `source_refs` 都能在 `extracted/*/content.md` 找到；
- `coverage.paragraphs_total` 与本章真实段落标记数一致；
- `status=complete` 时 `coverage.complete=true` 且段落全覆盖；
- `themes[].claim_ids` 不引用不存在的 claim。

## 与全书资产的关系

1. 逐章写 brief，再跨章合并；
2. 全书 `single/<book>.json` 仍是最终交付，brief 只做中间层；
3. brief 的 claim 可被提升为全书 `core_arguments`，但必须重新检查全书层面的去重、反证与分层；
4. `briefs/` 可选：短文本可直接写全书资产，不必为每章补 brief。

## 旧资产政策

- 0.9.0 之前完成的资产不逐章补 brief；逐章重读 199 章的成本高于收益，且旧资产的引用与分层已经通过现有门禁。
- 旧资产在 `metadata.brief_status` 标注 `not_backfilled_legacy`，避免“契约有了但旧书没有”被误读为遗漏。
- 试点回填只做一个样例：`project/investing/briefs/S002#C011.json`，用于证明旧书章节可以按同一契约表达；它不是全量追溯。
- 新增长篇书（超过 10 个父块）默认逐章写 brief；`run_checks.py` 会校验存在的 brief，但不会因为旧资产没有 brief 而失败。

## 最小示例

```json
{
  "schema_version": "1.0",
  "chapter_id": "S900#C002",
  "source_id": "S900",
  "title": "第一章 先看事实",
  "section_path": ["纯文本样本", "第一章 先看事实"],
  "status": "complete",
  "coverage": {
    "paragraphs_total": 2,
    "paragraphs_covered": 2,
    "paragraph_refs": ["S900#C002-P0001-P0002"],
    "complete": true
  },
  "themes": [{"theme": "事实与结论", "summary": "两者不能混为一谈。", "claim_ids": ["S900-A01"]}],
  "claims": [{
    "claim_id": "S900-A01",
    "claim": "事实可独立核对，结论是对事实的解释。",
    "evidence_type": "原文陈述",
    "evidence": "原文直接给出定义。",
    "source_refs": ["S900#C002-P0001"],
    "confidence": "高",
    "counter_evidence": []
  }],
  "actions": [],
  "boundaries": [],
  "open_questions": []
}
```

空数组是合法输出：本章没有可执行动作或边界时，不凑数。
