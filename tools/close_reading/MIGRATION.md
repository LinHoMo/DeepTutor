# DeepTutor 本地精读工具迁移

FunnelRead 0.27.1 的 MIT 许可见 [LICENSE](LICENSE)。运行代码取自 `a6b5f19883ad4cdc22b6ba2cb0484ce0ec0482c7`。

- 在 DeepTutor 的 `tools/close_reading` 内使用 `python -m funnelread`。命令行和 DSH 读取同一份 `funnelread/` 与 `skills/funnelread/`。
- 个人项目位于 DeepTutor 的 `data/close_reading/project/<类别>`，能力包位于 `data/close_reading/packs/<类别>`。调用时传入绝对路径，保留每个项目的 `project.json`、来源编号、锚点、批注和发布记录。
- 查旧项目时运行 `python -m funnelread status <项目绝对路径> --detailed`。生成新报告前先核对来源编号与旧项目的路径配置。
- DSH 使用 `plugins/dsh` 的本机目录链接。检查步骤见 [插件说明](plugins/dsh/README.md)。

**从 DeepTutor 阅读资料建库**

在 DeepTutor 根目录打开 PowerShell。资料 ID 可从“章节精读”导出的 Markdown 首段获取。以下命令会读取本机正文，生成逐章原句报告，回查第一条锚点并核对引用。

```powershell
$py = ".venv/Scripts/python.exe"
$cli = "tools/reading_project.py"
$material = Read-Host "资料 ID"
$result = & $py $cli run $material | ConvertFrom-Json
& $py $cli locate $result.first_anchor --project $result.project
& $py $cli check --project $result.project --profile audit
```

建库采用确定性规则提取原句。需要模型讲解时，在网页逐章生成精读后再次执行 `run`。通过原文核验的四问汇总在项目内的 `projections/S001/chapter-studies.md`。原文修改后会按新版本生成独立项目。

使用 `status --project data/close_reading/project/类别` 可查看迁入的旧库。对旧库局部重读时，草稿保存在 `reading/来源编号/draft/asset.json`。迁入的来源声明见 [EXTRACTION-PROVENANCE.md](../../data/close_reading/EXTRACTION-PROVENANCE.md)。
