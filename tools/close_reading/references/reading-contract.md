# 阅读契约与章节处置（schema 1.3）

## 为什么需要它

0.11.0 用“父块加载覆盖”和“论点引用覆盖”证明资产完整，但二者都不等于真的读过：

- 父块加载覆盖只说明分块被载入上下文，不说明模型看过；
- 引用覆盖只说明哪些章节被引用，没被引用的章节可能读过但没写进资产，也可能根本没读；
- 80% 引用率可以被“少数章节反复引用”刷出来。

schema 1.3 把“读到哪、每章怎么处置、哪些没读”写成可复核的数据，默认主题精读不再假装全书精读。

## 两个维度，不要混

| 维度 | 字段 | 回答的问题 |
|---|---|---|
| 范围 | `metadata.reading_contract.scope` | 这次声称读的是全书，还是主题？ |
| 生产 | `metadata.reading_contract.reading_mode` | 从零读、在旧资产上增量读、还是旧资产继承？ |

`incremental` 不是范围。`thematic + incremental` 仍然是主题精读：只对目标章节负责，范围外章节必须逐章说明未读或继承未复核。

## `metadata.reading_contract`

单文本资产（`schema 1.3`，`extraction_status=complete`）必填：

| 字段 | 类型 | 说明 |
|---|---|---|
| `scope` | `full` \| `thematic` | 默认 `thematic`；`full` 必须显式选择 |
| `reading_mode` | `fresh` \| `incremental` \| `legacy` | 生产方式；`legacy` 只用于旧资产标记 |
| `target_chapters` | `Cxxx[]` | `thematic` 的目标章节，必须全部已读；`full` 可为空数组 |
| `target_themes` | string[] | 本次精读的主题；必须能在 `theme_tree[].theme` 找到 |
| `chapter_disposition_file` | string | 相对结果目录的处置文件路径，如 `extracted/epub-livermore/quality/chapter-disposition.json` |
| `source_manifest_sha256` | string | 源 manifest（`parents.jsonl` 或 `manifest.json`）的 SHA256，防处置文件与源错配 |
| `inherited_from` | string | `reading_mode=incremental` 时必填，如 `v1` |

`metadata.citation_coverage` 必填，但只作诊断：

| 字段 | 说明 |
|---|---|
| `chapters_with_text` | 有正文章节的章节数（不含空章） |
| `chapters_cited` | 至少被一个论点直接引用的章节数 |
| `cited_ratio` | `chapters_cited / chapters_with_text`，保留 4 位小数 |
| `uncited_chapters` | 未被直接引用的章节 ID 列表 |

`metadata.reader_status` 四选一：`not_tested`（未做读者测试）、`selftest`（生成者模型自测）、`model_blind`（隔离上下文的模型交叉验证：答题 agent 只读交付稿、判卷 agent 只读 rubric，需 `tests/golden/blind/<sid>.json` 且 `reader_type`/`scorer_type`=`model_isolated`，证据等级为 `independent_model`，**不是真人盲评**）、`blind`（真人盲评，需另存记录）。

## 章节处置文件

路径由 `chapter_disposition_file` 指向，结构：

```json
{
  "source_id": "S001",
  "source_manifest_sha256": "…",
  "chapters": [
    {"chapter_id": "C004", "status": "read_cited", "cited_by": ["S001-A01"]},
    {"chapter_id": "C002", "status": "inherited_unverified", "reason": "继承 v1，本版未复核。"},
    {"chapter_id": "C001", "status": "empty"}
  ]
}
```

每条必须有 `chapter_id`、`status`；`read_cited` 必须有非空 `cited_by`，且每个 ID 都能在资产 `core_arguments[].argument_id` 找到；其余状态必须有 `reason`。章节集合必须与 `parents.jsonl` 枚举出的章节一致，不能漏章、不能造章。

| 状态 | 含义 | 允许的 scope |
|---|---|---|
| `read_cited` | 已读，并直接支撑至少一个论点 | `full` / `thematic` |
| `read_background` | 已读，作为背景但不直接引用 | `full` / `thematic` |
| `read_excluded` | 已读，判断与本主题无关而排除 | `full` / `thematic` |
| `empty` | 章节无正文（只有标题/空白） | `full` / `thematic` |
| `not_read` | 本版未读 | 仅 `thematic` 范围外 |
| `inherited_unverified` | 继承旧版阅读，本版未逐章复核 | 仅 `thematic` 范围外 |

## 判定规则

`full`：

- 所有有正文章节只能是 `read_cited` / `read_background` / `read_excluded`；出现 `not_read` 或 `inherited_unverified` 即 critical。
- `target_chapters` 可以留空，门禁以全部有正文章节为准。
- 合格线是 100% 章节有处置，不是 80% 被引用；`citation_coverage` 再低也不阻断，但必须在报告里披露。

`thematic`：

- `target_chapters` 必须非空，且每个目标章节只能是 `read_cited` / `read_background` / `read_excluded`；
- 范围外章节可以是 `not_read` 或 `inherited_unverified`，但必须逐章写 `reason`；
- `target_themes` 必须能在 `theme_tree` 找到；找不到即 critical。

通用：

- `source_manifest_sha256` 必须与当前源 manifest 一致；
- `citation_coverage` 必须能由资产引用复算，不一致即 critical；
- `chapter_disposition_file` 必须存在且可解析；
- multi 资产暂不适用阅读契约（`applicable=false`），不要给 multi 硬塞单书字段。

## 怎么生成

新书：

1. `prepare_book.py` 生成 `parents.jsonl`，枚举章节；
2. 按 `scope` 读目标章节，边读边记处置；
3. 写 `chapter-disposition.json`；
4. 写 `reading_contract`，复制 `source_manifest_sha256`；
5. 跑 `check_reading_contract.py`，再跑 `validate_output.py`。

旧 1.2 资产：

```bash
python -m funnelread tool run upgrade-1-3 \
  --asset project/<category>/single/<book>.json \
  --extract-dir project/<category>/extracted/<source> \
  --statement-map project/_tooling/tmp/<source>-statement-map.json \
  --scope thematic --reading-mode incremental --inherited-from v1 \
  --output project/_tooling/tmp/<source>-1.3.json --write-disposition
```

脚本只做可判定迁移：已引用章节标 `read_cited`，空章标 `empty`，其余按 `reading_mode` 标 `inherited_unverified` 或 `not_read`；**不会**把未读章节标成已读。论点性质必须由 `--statement-map` 显式给出，脚本不猜。

## 命令与产物

```bash
python -m funnelread tool run check-contract --results-dir project/<category>
```

输出 `quality/reading-contract.json`，含每个资产的 `applicable`、`critical`、`warnings`、章节计数与 `cited_ratio`。`run_checks.py --profile standard` 起纳入该检查；`audit` 也跑。

发布前由 `finalize_release.py` 复核 `reading-contract.json`，并要求 `critical=0`。`reading_contract` 或章节处置改动后，资产哈希会变，必须重跑 `finalize_release --force --promote`，否则 `check_best_pointer` 会失败。

## 常见错误

- **硬凑引用（R3 纪律：不支持则留白不引）**：执行体找不到能支持主张的锚点时，
  正确动作是降低该主张的 `statement_type`、补 `basis_refs` 并降置信度，或干脆不写
  这条主张；把"最像的段落"当锚点挂上去是编造的近亲。引用的可解析性由门禁保证，
  但"这段原文真的支持这句话"门禁只能初筛（`verify_evidence` 的重叠与矛盾检测），
  生成侧的纪律是：**没有支持就留白，不得为了通过检查而引用**（借 OpenScholar 的
  post-hoc 归因原则：不支持的语句不挂引用）。
- 把 `citation_coverage` 当阅读覆盖：引用少不等于没读，引用多也不等于读完；以章节处置为准。
- `thematic` 只写目标章节、不写范围外：门禁要求章节集合完整，范围外也要逐章落状态。
- 用 `full` 但保留 `inherited_unverified`：这是把旧版继承伪装成全书精读，直接 critical。
- `target_themes` 写了资产里没有的主题：主题是精读目标，不是愿望清单。
- 改了资产/Markdown 不重跑发布事务：release manifest 与 `best.json` 哈希会旧，指针门禁失败。
