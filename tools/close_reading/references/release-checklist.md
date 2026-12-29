# 发布检查清单

> 本清单面向完整仓库。核心包只保证 `run_checks.py --profile core` 可跑；`pipeline.py`、`build_core_bundle.py`、S002 audit 等命令在核心包内不存在。

## 本地必须跑

```bash
python -m unittest discover -s tests -p "test_*.py"
python -m funnelread tool run checks --results-dir project/investing --profile audit
python -m funnelread tool run check-vault --results-dir project/investing
python -m funnelread tool run check-contract --results-dir project/investing
python -m funnelread tool run finalize --help
python -m funnelread tool run check-best --results-dir project/investing
python -m funnelread tool run checks --results-dir tests/fixtures/ci-results --profile core --skip-regression
python -m funnelread tool run checks --results-dir tests/fixtures/ci-results --profile standard --skip-regression --allow-empty-assets
python -m funnelread tool run checks --results-dir tests/fixtures/ci-results --profile audit --skip-regression --allow-empty-assets
python -m funnelread tool run pipeline status --book-dir project/investing/extracted/pdf-li-daxiao
python -m funnelread tool run core-bundle --output project/_tooling/dist/funnelread-core.zip
python -m pip check
python -m compileall -q scripts tests
```

## CI 与真实数据的偏差

- 公开 CI 的 audit 档运行 `tests/fixtures/ci-results`，不是 S002 真书；S002 原始数据在 `.gitignore` 的 `project/` 下，不能进公开仓库。
- S002 的 audit 23/23、standard 18/18 是本地手动结果；CI 只能证明“审计档本身可跑”，不能证明“S002 数据仍全绿”。
- 发布说明必须写清这一点，不得把 CI 的夹具通过当成 S002 的 23/23。
- CI 夹具没有 `single/` 资产，`check_pack` 的资产绑定与论点覆盖对账在 CI 中不生效；真书内容与能力包只能在本地 audit 验证。
- 真实数据检查失败时，先看 `quality/checks-summary.json`、`quality/reading-contract.json` 与 `quality/history/pre-*/`，不要直接改阈值。
- `pipeline.py status` 在手动 audit 后可能显示 `verify` / `report` 为 `stale`（报告哈希变了），只要 `failed=0` 就不阻塞发布；不要为了消掉 stale 改历史报告。
- `finalize_release` 是唯一允许更新 `best.json` 的入口；不要手工改哈希。改了资产/Markdown/quality 后必须重跑 `finalize_release --force --promote`，否则 release 与 best 指针哈希会旧。
- 资产重建后必须重跑 `funnelread/toolchain/export/build_pack.py` 并更新 `capabilities.json` 的 `asset_sha256`；否则 audit 的 `check_pack` 会以“绑定哈希过期”直接失败。
- single/multi 报告都必须由 `funnelread/toolchain/render_report.py` 生成 `report-v1`；`check_report_consistency` 只接受 report-v1，legacy 手写稿发现即失败，版本、哈希、论点 ID、数量或锚点不一致也会被拒绝。改 JSON 后先重渲染，再 finalize。
- standard/audit 在存在资产时还会要求 `obsidian/` vault 通过 `check_vault.py`；改 single/multi/children.jsonl 后必须重跑 `render_vault.py`，否则哈希/块锚点/覆盖检查失败。
- **发布与 audit 的顺序有循环依赖**：`check_best_pointer` 只出现在 audit 档，且校验 `best.json` 里的 Markdown/JSON 哈希；一旦重建了交付稿，audit 必先失败，而 `finalize_release` 又要求 `checks-summary` 通过。正确顺序是 `standard` → `finalize_release`（先把新哈希写进 best）→ `audit` → `finalize_release`（把 audit 结果与 `23/23` 标签钉进清单）。反过来做会卡死，也**不要**为了绕过而跳过 `--require-best`。

## 核心包

`core-package.json` 是核心包白名单：只含 `SKILL.md`、核心参考文档、`funnelread/toolchain/lib`、19 个 core 入口（显式清单）、`funnelread/toolchain/render_report.py`、`funnelread/toolchain/render_vault.py`、`funnelread/toolchain/check_vault.py`、`funnelread/toolchain/export/run_checks.py` 与 `funnelread/toolchain/export/render_schema_doc.py`，共 60 个文件；`exclude` 显式排除一次性迁移脚本 `funnelread/toolchain/core/enrich_assets.py`。`funnelread/toolchain/export/build_core_bundle.py` 生成 `funnelread-core.zip`，不包含 `funnelread/toolchain/ingest`、其余 `funnelread/toolchain/export`、`packs`、`project` 与测试夹具。

核心包用于“只做纯文本精读”的分发场景；需要 PDF/OCR/视觉/能力包时，使用完整仓库或按需安装摄取依赖。核心包含 `references/reading-contract.md` 与 `funnelread/toolchain/core/check_reading_contract.py`；`finalize_release.py` 只在完整仓库的 `funnelread/toolchain/export/` 下，核心包不含发布事务，不能用核心包更新 `best.json`。

## 发布前人工确认

0. **新检查项必须有负样本（learn-skill 纪律，R3 起）**：新增或收紧任何检查项时，
   必须同时交付一个"故意违规"的负样本用例，证明该检查真的能抓到它声称抓的问题；
   没有负样本的新检查项不算交付（"新检查项没有负样本等于没测"）。
   正例见 `tests/test_r3_competitive.py`（隔离区/精确率/泄漏检测各配正负样本）；
   Yi B002 的教训同源：负例必须落在会被检视的字段上，否则是假负例；

1. `SKILL.md` ≤150 行，`core/` 入口 ≤19（0.15.1 起含 `check_multi_binding`，预算由 18 上调）；
2. 默认路径仍是 3 条命令，未偷偷加必跑步骤；
3. 新增字段只进 1.3 契约，旧 1.0/1.1/1.2 资产仍可读；
4. 1.3 单文本资产有 `reading_contract`、`citation_coverage`、`statement_type`、`reader_status`；非原文主张有 `basis_refs`；
5. 无硬编码本机绝对路径；
6. 代表性 `--help` 均可用；
7. 变更已写入 `CAPABILITIES.md` 与 `MIGRATION.md`；
8. `reanalysis/best.json` 的 JSON/Markdown 哈希、release 指针与 `single/`、快照一致；`compare_assets.py` 对新旧版本无回归；
9. `check_reading_contract.py` 的 `critical=0`；`thematic` 范围外章节逐章有状态，`full` 没有 `not_read`/`inherited_unverified`。
