# 本地工具的维护顺序

1. 对照 [CAPABILITIES.md](CAPABILITIES.md) 检查命令和工具登记。增改内容结构时同步 `references/` 和便携技能中对应的 schema。
2. 对照 [MIGRATION.md](MIGRATION.md) 检查项目路径、来源编号和历史引用。使用隔离的样例项目验证升级。
3. 在本目录运行 `python -m unittest discover -s tests` 和 `python skills/funnelread/selfcheck.py`，再运行 `node plugins/dsh/scripts/selftest.mjs`。真书回归测试按原布局查找测试副本中的 `project/` 与 `packs/`。
