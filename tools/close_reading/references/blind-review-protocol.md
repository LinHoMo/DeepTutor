# 真人盲评协议（0.13.0 P0-1）

## 为什么需要它

`reader_status=selftest`（模型自测）只能证明资产"结构上可检索"，不能证明真人读得懂。项目自 0.10.0 起把真人盲评列为最大证据缺口，本协议把它变成可执行的、可核对的流程。

盲评是 P0 中唯一无法由代码自证的项：脚本只能验证"记录存在且格式正确"，不能替真人回答问题。因此本协议要求记录含读者代号、用时与逐题答案，并由 `check_evidence_provenance.py` 核对。

## 前置条件

1. 被测者**未读过**对应资产的 Markdown/JSON，也未见自测记录（`reader-test-S002.md`）的题目。
2. 题目必须与自测题目不同，从原文中另选，避免"背答案"。
3. 被测者只拿到资产交付稿（`single/<book>.md`），必要时可查 `parents.jsonl`，但不能看评分报告。

## 五问问卷模板

每本书生成一份 `<source_id>-blind.md`，5 个问题覆盖四层漏斗：

| 编号 | 考察层 | 题型要求 |
|---|---|---|
| Q1 | 全景 | 这本书的核心问题与作者最终结论是什么？ |
| Q2 | 思想 | 作者给出的关键判断是什么？它依赖什么论据？ |
| Q3 | 落地 | 作者明确给了哪些方法？各自的适用前提是什么？ |
| Q4 | 边界 | 作者承认了哪些局限或反例？ |
| Q5 | 溯源 | 任选一条结论，写出可回原文核对的锚点。 |

每题记录：`question` / `answer` / `used_only_toc`（是否只看目录就能答）/ `chapter_refs`。

## 通过线

- **至少 4/5** 问题被正确回答（题库为 6 题时按 **5/6**）（判定标准写在记录里，由复核人签字）。
  - 逐题判定口径（0.14.0 起统一）：**命中 ≥2/3 得分点，且答案中没有与该题要点相反的陈述**，该题才记为正确。「每个得分点全中才算对」会把只漏一个子句、但实质理解正确的回答判否，与「问题被正确回答」的原意不符；反之，答案把限定条件说反（例如把「两种方式无绝对好坏」答成「应当远离投机」）即使命中多数得分点也判否。
- **至少 3/5** 问题不能只看目录回答（6 题时为 **4/6**），否则资产只是目录的复述。
- 引用锚点 5/5 可解析；冲突 0。

## 记录格式

```json
{
  "source_id": "S002",
  "reader_code": "R-01",
  "reviewed_at": "2026-11-24",
  "elapsed_minutes": 25,
  "asset_sha256": "...",
  "answers": [
    {"id": "Q1", "answer": "...", "used_only_toc": false, "chapter_refs": ["S002#C003"]}
  ],
  "correct_count": 5,
  "not_toc_count": 5,
  "reviewer": "人工复核人代号",
  "pass": true
}
```

路径：`tests/golden/blind/<source_id>.json`。资产哈希变化后盲评记录失效，必须重做。

## 门禁行为

- `check_evidence_provenance.py`：`reader_status=blind` 但无记录/记录 `pass=false`/哈希不匹配 → critical。
- `reader_status!=blind`：不阻断，但 `finalize_release.py --require-blind` 开启时禁止 promote。
- 发布报告中的 `evidence_grade`：`blind` + 记录通过 = `external`；否则 `engineering`。

## 隔离模型交叉验证（0.13.1，`reader_status=model_blind`）

真人盲评成本高，AI 可以完成一档**诚实命名的中间验证**：不是真人，但比生成者自测（`selftest`）更独立。独立性来自**上下文隔离**而非物种：

1. **答题 agent**：独立上下文，只拿到交付稿 `single/<book>.md` 和 5–6 道新题（与 `reader-test-<sid>.md` 自测题不同）；禁止读资产 JSON、rubric、自测答案、评分器。凭笔记作答。
2. **判卷 agent**：另一个独立上下文，只拿到 rubric 标准要点和答卷，不知道答题者身份，逐题判是否命中要点。
3. **记录**：`tests/golden/blind/<sid>.json` 标 `reader_type=model_isolated`、`scorer_type=model_isolated`、`evidence_grade=independent_model`、通过线同真人（4/5 或 5/6 正确、3/5 或 4/6 非目录可答）、`asset_sha256` 绑定交付稿。

通过线仍为 4/5（5 题）或 5/6（6 题）正确、3/5（4/6）非目录可答；`check_evidence_provenance.py` 会核对类型匹配——**用 `model_isolated` 记录声称 `reader_status=blind` 是 critical**，防止 AI 交叉验证冒充真人盲评。

证据阶梯：`engineering`（助手初标/自测）< `independent_model`（隔离模型交叉验证）< `external`（真人）。`model_blind` 属 `independent_model`，对外只能说"经隔离模型交叉验证"，不能说"真人盲评通过"。

**未校准裁判不报分（R3，借 Provenote）**：任何 LLM 判卷/裁判分数，凡未经过"该裁判 vs
人类评级"的一致性校验，一律标注 `not_calibrated` 并不得作为通过线证据单独引用。
这与证据阶梯同构：裁判自身也是 `engineering` 级证据，只能引导人工复核，
不能替人签字。Provenote 的实测（llm_judge 3.694/5 标注 not calibrated，因为
没有裁判通过对照人类评级的校验）是这条纪律的参照实现。

## 当前状态（0.13.1）

S001、S002：`reader_status=model_blind`，隔离交叉验证 5/5 通过、5/5 非目录可答（`tests/golden/blind/S00{1,2}.json`）。**仍无真人通过真人协议**。对外不得声称 `external` 或"真人盲评通过"。
