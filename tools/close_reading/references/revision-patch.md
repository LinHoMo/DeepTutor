# 已有资产修订补丁（0.12.0）

`revise_asset.py` 不是重新生成器。它以已有 JSON 资产为底，只应用人写好的补丁；默认不覆盖原文件，也不自动改置信度。

## 命令

```bash
python -m funnelread tool run revise \
  --base project/investing/reanalysis/v4/01-股票作手回忆录.json \
  --patch project/investing/reanalysis/patches/S001-candidate.json \
  --parents project/investing/extracted/epub-livermore/parents.jsonl \
  --allow-chapters C022,C023,C024 \
  --out-dir project/investing/reanalysis/candidate/S001
```

- `--parents` 给出后，补丁里的新锚点必须真实存在于 `parents.jsonl`；不给只校验章节号，并在报告里提示。
- `--allow-chapters` 是本次允许补证据的章节白名单；补丁引用白名单外章节直接失败。
- 输出目录已有 `asset.json` 时拒绝覆盖；确需覆盖必须显式 `--force`。
- `--validate` 在写完后调用 `validate_output.py`。

## 补丁字段

```json
{
  "patch_id": "S001-v2",
  "source_id": "S001",
  "asset_version": "v2",
  "supersedes": "v1",
  "change_summary": ["新增 A13 操纵与历史边界", "修复 A11 引用并集"],
  "metadata": {
    "reading_contract": {
      "scope": "thematic",
      "reading_mode": "incremental",
      "inherited_from": "v1"
    },
    "scope_exceptions": [
      {"argument_id": "S001-A13", "terms": ["只能"], "reason": "作者原文用'只能作为历史案例'的限定表述"}
    ]
  },
  "append_arguments": [
    {
      "argument_id": "S001-A13",
      "argument": "市场操纵与内幕叙事只能作为历史案例，不能转化为当代策略。",
      "statement_type": "综合归纳",
      "basis_refs": ["S001#C022-P0003", "S001#C023-P0005"],
      "evidence": [
        {
          "claim": "旧时代的控盘花招大多已过时、作废或非法。",
          "source_refs": ["S001#C022-P0003", "S001#C023-P0005"]
        }
      ],
      "source_refs": ["S001#C022-P0003", "S001#C023-P0005"],
      "confidence": "高",
      "confidence_basis": "两个不同章节的直接段落支持。",
      "section_path": ["第19章"],
      "evidence_type": "案例"
    }
  ],
  "update_arguments": [
    {
      "argument_id": "S001-A11",
      "set": {"source_refs": ["S001#C020-P0023", "S001#C020-P0025"]}
    }
  ],
  "append_themes": [
    {"theme": "市场认知、信息与操纵边界", "argument_ids": ["S001-A01", "S001-A13"]}
  ],
  "update_themes": [
    {"theme": "市场认知、信息与操纵边界", "set": {"argument_ids": ["S001-A01", "S001-A13"]}}
  ],
  "append_concepts": [
    {"term": "止损", "definition": "把单笔损失限制在可承受范围。", "source_refs": ["S001#C008-P0046"]}
  ],
  "append_actions": [
    {"step": 12, "action": "把操纵案例只作为识别出货结构的材料。", "basis": "解读", "source_refs": ["S001#C023-P0005"]}
  ],
  "append_limitations": [
    {"issue": "旧时代操纵手法的法律环境与今天不同。", "type": "局限", "source_refs": ["S001#C022-P0003"]}
  ]
}
```

## 自动做的事

1. **引用归一**：每个论点顶层 `source_refs` 自动补齐 `evidence` 里的全部锚点。A11 这类“顶层是 evidence 子集”的问题会被修正，并在 `revision.json.normalized_refs` 记录补了哪些。
2. **补丁引用白名单**：`append_*` 和 `update_*` 里的所有 `source_refs` 都会检查章节白名单与 `parents.jsonl`。
3. **置信度建议**：按“两个不同章节 = 高；单章 = 中；无引用 = 低”给出 `confidence_suggestion`，但**不自动改写**。要改必须在补丁里显式 `update_arguments`。
4. **人读 diff**：`diff.md` 列出新增论点、修改字段、引用数量变化、置信度复核建议。

## 发布事务

修订只产 candidate，不自动改 `best.json`：

```bash
python -m funnelread tool run finalize --results-dir project/<category> \
  --source-id S001 --version v3 \
  --asset <new-version>/asset.json --report <new-version>/asset.md \
  --delivery-json project/<category>/single/<book>.json \
  --delivery-md project/<category>/single/<book>.md \
  --toolchain 0.15.2 --promote
```

`finalize_release` 复核资产/Markdown/quality/source manifest，写 `releases/<source>/<version>.json`；只有 `--promote` 才原子更新 `best.json`。改了资产或 Markdown 后不重跑，`check_best_pointer` 会失败。

## 不做的事

- **最小 diff 修订（R3，借 OpenScholar 自反馈编辑原则）**：补丁只改受本次结论影响的
  论点/字段；未受影响章节的既有引用、置信度、`display.key_points` 一律保留，
  不"顺手重写"。`update_arguments` 的 `set` 只写要改的字段，其余字段保持原值。
- **recommendation_only 通道（R3，借 sansheng-distill 签署制）**：外部模型（隔离验证、
  其他 agent、审阅建议）对补丁的意见只能以 `recommendation_only` 记录在
  `change_summary` 或 `metadata` 中，**不得直接进入 `append_*` / `update_*`**；
  正式改动必须由 `metadata.reviewed_by` 显式登记的人（或 main_agent）署名的补丁承载。
  换言之：建议是建议，署名才是改动。
- 不自动重写 Markdown；改 JSON 后用 `funnelread/toolchain/render_report.py` 重新生成 `report-v1`，再跑 `check_report_consistency.py` 与 `finalize_release.py`。
- 不自动判断“论点措辞是否越界”；`check_asset_quality.py` 只列候选词，最终由人确认 `scope_exceptions`；非原文主张跳过范围词。
- 不自动把未读章节标成已读；`reading_contract` 与章节处置由人显式给出。
- 不合并旧版本；`v1` 保留，`best.json` 只记录 release 指针。
- 多书资产必须给 `source_id`，否则拒绝 `append_*`，避免把同一论点写进两本书。
