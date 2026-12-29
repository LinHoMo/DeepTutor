# 语义切章：structure map

无标题长文本如果直接交给 `prepare_book.py`，只能得到一个巨型章节。`--structure-map` 允许模型先提出章节结构，再由确定性脚本校验并重建。模型只做分组，不生成或改写正文。

## 何时用

- 无标题、标题层级不可靠或全书只有一个大章的长文本；
- 需要让章节简报、`section_path` 和章节引用可用；
- 原文有标题时不建议覆盖；如确需重组，使用 `strategy: "hybrid"` 并在 `notes` 说明理由。

## 文件格式

```json
{
  "schema_version": "1.0",
  "source_id": "S901",
  "strategy": "semantic",
  "notes": "按论证主题分组，不改变段序。",
  "sections": [
    {"title": "事实与结论", "level": 1, "paragraph_start": 1, "paragraph_end": 2},
    {"title": "边界与反证", "level": 1, "paragraph_start": 3, "paragraph_end": 4}
  ]
}
```

约束：

1. `sections` 至少 2 段；
2. 第一段 `paragraph_start` 必须为 1；
3. 每段 `paragraph_start` 必须等于上一段 `paragraph_end + 1`，不允许跳段、重叠或倒序；
4. 最后一段的 `paragraph_end` 必须等于正文总段落数；
5. `source_id` 必须与 `--source-id` 一致；
6. `title` 非空且不重复，`level` 为 1–6；
7. 模型不得借切章改写段落文本；脚本只重排章节容器。

## 命令

```bash
python -m funnelread tool run prepare-book <book.md> <results_dir>/extracted/<book> \
  --source-id S901 --title "<书名>" --structure-map <section-map.json>
```

成功后 `manifest.json` 增加：

```json
{
  "structure": {
    "origin": "model_section_map",
    "source": "section-map.json",
    "schema_version": "1.0",
    "strategy": "semantic",
    "sha256": "…",
    "section_count": 2,
    "coverage_complete": true
  }
}
```

`run_checks.py` 的结构门禁会检查 `sha256`、`coverage_complete` 和 `section_count ≥ 2`；缺一项即失败。

## 不保证

- 不保证模型的章节命名符合原书目录；命名是“可读分组”，不是原文事实；
- 不保证语义切分优于原文标题；有标题时优先保留原标题；
- 不接受跨段移动、删段或合并段；段落编号 `Sxxx#Cxxx-Pxxxx` 在重建后重新分配，旧引用必须重新生成。
