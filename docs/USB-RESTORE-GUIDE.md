# DeepTutor 从 U 盘恢复、迁移与 EasyTier 组网指南

> 完整指南位于 `Backup\DeepTutorBackup\DeepTutor\docs\USB-RESTORE-GUIDE.md`。以下相对路径从 `Backup\DeepTutorBackup` 开始。
> 备份时间、文件数和校验结果见 `BACKUP_INFO.txt`。原理和更多命令见项目内的 `docs\迁移与备份指南.md`。

## 日常备份方向

**电脑本机 → U 盘。** 每次在本机 `C:\Users\31103\Desktop\DeepTutor` 完成修改和验收后，从本机运行第 7 节的命令。用 `Backup\DeepTutorBackup\.usb-backup-root` 确认盘符。

备份完成后核对 `BACKUP_INFO.txt` 中的来源、时间和校验结果，确认 `SHA256.json` 已生成，服务已恢复。仅在明确要求恢复或迁移时，才按第 2、3、5 节从 U 盘拷回电脑。

- `Backup` 下有五个实体目录。`DeepTutorBackup` 保存项目和运行环境，`Magpie`、`DSH`、`Codex`、`EasyTier` 分别保存应用文件。四个配套目录的校验清单为 `Backup\files.json`。
- 项目镜像排除机器相关的 `.venv` 和临时文件。恢复时先用 uv 按 `requirements.lock` 重建环境，再执行第 2 或第 3 节的两条补丁命令。安装包由 uv 缓存或软件源提供。
- **仅备份到 U 盘**：电脑上不再保留自动周备份，`DeepTutor Weekly Backup` 计划任务已停用；以后要更新备份，对助手说「重新备份到 U 盘」即可（执行 `tools\backup_to_usb.ps1`）。
- 文件可直接打开，包含个人学习档案、模型服务商和组网密钥。迁移到新机时按需重新登录。
- 配套应用恢复步骤见 `Backup\00 备份目录与更新说明.txt`。DSH 和 Codex 的全局指令相同时共用一份 `DSH\AGENTS.md`。

## 1. U 盘备份目录结构

```text
D:\Backup\DeepTutorBackup\
├─ README.md                     ← 恢复入口
├─ BACKUP_INFO.txt               ← 备份时间 / 路径 / 文件数 / 大小
├─ SHA256.json                   ← 停服时的项目文件摘要
├─ DeepTutor\                    ← 项目快照（可直接拷回 C:\Users\31103\Desktop\DeepTutor；不含可重建的 .venv）
│  ├─ data/knowledge_bases/      ← 8 个独立库，每库含 raw 和版本索引
│  ├─ data/source_materials/     ← 原件按知识库名分八类，课程设计定稿在 mechanical-design/Ⅱ-4手绘修订版
│  ├─ data/close_reading/        ← 精读原书、笔记、两套资料库、能力包和来源说明
│  ├─ data/资料索引.csv、入库索引.csv  ← 原件、解析文本、书籍与生效索引对应关系
│  ├─ data/user/                 ← 设置、会话、工作区，含 workspace/reading 与 workspace/book
│  ├─ data\memory\ data\partners\ data\cron\
│  ├─ models/                    ← 向量、重排、SenseVoice 语音识别模型
│  ├─ docs/ tools/               ← 迁移指南、备份脚本、学习与语音补丁、离线脚本
│  ├─ tools/close_reading/       ← 精读工具和 plugins/dsh 插件
│  ├─ setup.json embedding-setup.json requirements.lock README.md
│  └─ .git\
├─ Environment\
│  ├─ Startup/                   ← 旧快照可能带有手动启动脚本，仅供查阅
│  ├─ ScheduledTasks\            ← DeepTutor HealthCheck / Weekly Memory 的 XML + 任务状态摘要
│  ├─ Firewall\rules.txt         ← DeepTutor / EasyTier / Magpie 相关防火墙规则记录
│  └─ Env\                       ← 版本信息、相关环境变量、deeptutor.cmd PATH 桥
└─ legacy-local-backups\         ← 原来放在电脑 Documents\DeepTutorBackup 的轻量周备份 zip（归档）
```

> `.venv\`（Python 3.12 虚拟环境）**故意不放进 U 盘备份**：它和本机路径、Windows 平台绑定，换了路径/电脑本来就要重建；`requirements.lock` 已锁定全部依赖，用 uv 可完整重建。`models\`、知识库 `raw`、`data\source_materials` 是核心，必须保留；Magpie 可以换成任意 OpenAI 兼容网关。

## 2. 场景 A：同一台电脑恢复（最省事）

适用于系统重装/误删后恢复，目标路径保持 `C:\Users\31103\Desktop\DeepTutor`。

1. 插上 U 盘，先确认盘符（当前是 `D:`；换电脑后可能变化，下文用 `<U>:` 表示）。
2. 停掉占用程序，把项目拷回原位（保留时间戳；先建父目录）：
   ```powershell
   robocopy "<U>:\Backup\DeepTutorBackup\DeepTutor" "C:\Users\31103\Desktop\DeepTutor" /E /COPY:DAT /DCOPY:T /R:2 /W:2
   ```
3. 重建 Python 虚拟环境（U 盘备份不含 `.venv`；先装好 **uv 0.12.x** 和 **Node.js ≥ 22**，且能访问 PyPI） 同时安装 Git，执行 `git --version` 确认可用。学习补丁通过 `git apply` 安装。
   ```powershell
   cd C:\Users\31103\Desktop\DeepTutor
   git --version
   uv venv --python 3.12 .venv
   uv pip install --python .venv\Scripts\python.exe -r requirements.lock
   ./.venv/Scripts/python.exe tools/sync_deeptutor.py --apply
   ./.venv/Scripts/python.exe tools/apply_voice.py --prepare
   & .venv\Scripts\deeptutor.exe --help | Select-Object -First 3   # 能打印帮助即成功
   ```
4. 恢复 EasyTier（Windows 以管理员 PowerShell 操作）：
   - 若新机没装过 EasyTier：先安装同版本 **EasyTier 2.7.2** Windows 版（安装时勾选作为 Windows 服务），或把备份里的 `..\EasyTier\Program\*` 拷到 `C:\Program Files\EasyTier\` 后注册服务：
     ```powershell
     sc.exe create easytier start= auto binPath= "\"C:\Program Files\EasyTier\easytier-core.exe\" -c C:\ProgramData\EasyTier\config.toml" DisplayName= "EasyTier Mesh VPN" depend= rpcss/dnscache
     ```
   - 把备份的 `..\EasyTier\config.toml` 拷回 `C:\ProgramData\EasyTier\config.toml`（**若旧电脑还在同一网络里在线，先不要直接用旧 IP `.1`，见第 4 节 IP 冲突**）。
   - `Restart-Service easytier`，然后检查：
     ```powershell
     & "C:\Program Files\EasyTier\easytier-cli.exe" node
     & "C:\Program Files\EasyTier\easytier-cli.exe" peer
     ```
5. 开机自启统一使用第 7 步的 DeepTutor HealthCheck 任务。旧版 Startup 脚本留在备份中，避免重复拉起本地服务。
   开始菜单快捷方式可指向部署目录下的 `.venv/Scripts/pythonw.exe`，参数为 `-B "C:/Users/31103/Desktop/DeepTutor/tools/healthcheck.py" --open-chat`。换机时请将脚本路径改为实际路径。打开后会等到聊天页、API 和通用工作区就绪再启动浏览器。
6. 恢复环境变量（当前用户）：
   ```powershell
   setx DEEPTUTOR_HOME "C:\Users\31103\Desktop\DeepTutor"
   setx DEEPTUTOR_LOCAL_BIN "C:\Users\31103\Desktop\DeepTutor\.venv\Scripts\deeptutor.exe"
   # 并把 C:\Users\31103\Desktop\DeepTutor\.venv\Scripts 加回用户 PATH
   ```
   相关值原样保存于 `Environment\Env\environment-relevant.txt`。
7. 恢复计划任务（只恢复值守和记忆整理；**不要恢复**旧的本机周备份任务）：
   ```powershell
   schtasks.exe /Create /TN "DeepTutor HealthCheck" /XML "<U>:\Backup\DeepTutorBackup\Environment\ScheduledTasks\DeepTutor HealthCheck.xml" /F
   schtasks.exe /Create /TN "DeepTutor Weekly Memory" /XML "<U>:\Backup\DeepTutorBackup\Environment\ScheduledTasks\DeepTutor Weekly Memory.xml" /F
   ```
   任务 Action 都通过项目内 `tools\run_hidden.vbs` 隐藏运行，不会弹黑框；路径硬编码为 `C:\Users\31103\Desktop\DeepTutor`，路径不同要先改 `run_hidden.vbs` 参数中的脚本路径并重新导出/创建任务。
8. 防火墙（管理员 PowerShell；本机当前规则也记录在 `Environment\Firewall\rules.txt`）：
   ```powershell
   New-NetFirewallRule -DisplayName 'DeepTutor Web (EasyTier)' -Direction Inbound -Action Allow -Protocol TCP -LocalPort 3782 -RemoteAddress 10.126.126.0/24
   New-NetFirewallRule -DisplayName 'DeepTutor API (EasyTier)' -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8001 -RemoteAddress 10.126.126.0/24
   ```
   若只想允许手机：把 `10.126.126.0/24` 换成手机虚拟 IP（当前 `10.126.126.2`）。EasyTier 安装器一般会自动放行它自己的程序和虚拟网卡；没有时放行 `easytier-core.exe`。
9. LLM 网关（二选一）：
   - 使用 Magpie：把 `..\Magpie\Program\*` 拷回 `%LOCALAPPDATA%\Programs\magpie\`，把 `..\Magpie\config\*` 拷回 `%USERPROFILE%\.config\magpie\`，启动 Magpie（监听 `127.0.0.1:3425`）。按需重新登录。配套应用恢复顺序见上级目录的《00 备份目录与更新说明.txt》。
   - 或改项目 `setup.json` 的 `llm.base_url` 指向任意可用的 OpenAI 兼容网关，并设置对应 API Key 环境变量。
10. 启动并验收：
   ```powershell
   & "C:\Users\31103\Desktop\DeepTutor\tools\healthcheck.ps1"
   ```
   验证：
   ```powershell
   (Invoke-WebRequest http://127.0.0.1:8790/health -UseBasicParsing).StatusCode        # 200
   (Invoke-WebRequest http://127.0.0.1:8791/health -UseBasicParsing).StatusCode  # 200
   (Invoke-WebRequest http://127.0.0.1:8001/api/system/status -UseBasicParsing).StatusCode  # 200
   (Invoke-WebRequest http://127.0.0.1:3782/ -UseBasicParsing).StatusCode             # 200
   & "C:\Users\31103\Desktop\DeepTutor\.venv\Scripts\deeptutor.exe" kb list            # 8 个库 ready
   & "C:\Users\31103\Desktop\DeepTutor\.venv\Scripts\deeptutor.exe" kb search heat-final "期末自测卷" --mode hybrid
   ```
   数学一整理后的本机清单包含 8 个库、103 份入库文档，默认库为 `heat-final`。书籍和阅读区各有 17 本、3,683 页，通用工作区下有“全部原书”和五个专题资料组。Ⅱ-4 手册和图册保留原件及知识库文字版。恢复旧快照时，以快照内的资料索引和入库索引为准。

## 3. 场景 B：迁移到另一台 Windows 电脑

**核心原则：保持项目路径不变最省事（`C:\Users\31103\Desktop\DeepTutor`）。**

1. 新机基础环境：Windows；安装 **uv 0.12.x**、**Node.js ≥ 22**（`node -v` 能在 PATH 里）；无需手动装 Python，uv 可装 3.12。 同时安装 Git，执行 `git --version` 确认可用。学习补丁通过 `git apply` 安装。
2. 备份拷贝：把 U 盘里 `Backup\DeepTutorBackup\DeepTutor` 拷到新机 `C:\Users\31103\Desktop\DeepTutor`（U 盘备份不含 `.venv`），然后重建虚拟环境（旧机若仍在用，不影响旧机自己的 `.venv`）：
   ```powershell
   cd C:\Users\31103\Desktop\DeepTutor
   git --version
   uv venv --python 3.12 .venv
   uv pip install --python .venv\Scripts\python.exe -r requirements.lock
   ./.venv/Scripts/python.exe tools/sync_deeptutor.py --apply
   ./.venv/Scripts/python.exe tools/apply_voice.py --prepare
   ```
   `requirements.lock` 是本机 Windows 环境快照（含 `deeptutor[full]==1.7.7` 等）。
3. 参照第 2 节第 4–9 步，恢复上级目录里的 `EasyTier`、`Magpie` 及 `Environment` 中的计划任务、防火墙和环境变量。
4. **不同路径时**，按项目内 `docs/迁移与备份指南.md` 的 A7 更新知识库和计划任务中的绝对路径，核对工作区注册路径后再启动。
5. **旧机处理**：如果新机沿用 `.1` 这个虚拟 IP，旧机必须先停掉 `easytier` 服务和 DeepTutor 自启；如果旧机继续在线，新机改 `.3`（见第 4 节）。
6. 验收同第 2 节第 10 步；手机端把访问地址从旧机 IP 换成新机 IP。

## 4. EasyTier 组网怎么复刻（大白话）

- EasyTier 给每台设备加一块虚拟网卡 `et_1`，相当于把所有信任设备接进一个**专属内网对讲频道**。
- `config.toml` 里：
  - `network_name = "3110324187"` + `network_secret`（在备份的 `config.toml` 里，注意保密）= 频道名 + 暗号；所有设备必须一致；
  - 5 个 `[[peer]]` 公共地址（端口 11010）= 碰头点/中转站，让没有公网 IP 的电脑和在外用 4G/5G 的手机也能互相找到；
  - `ipv4 = "10.126.126.1/24"` = 电脑门牌号；手机当前是 `10.126.126.2/24`；同一频道不能重复；
  - `instance_name` / `hostname` = 设备名 `lin-pc`；`rpc_portal = 127.0.0.1:15888`。
- 当前流量路线：手机（装 EasyTier，IP `.2`）→ 虚拟内网 → 电脑 `10.126.126.1:3782`（DeepTutor Web）→ 本机 `127.0.0.1:8001`/`8790`/`3425`。**8790（embedding）只监听本机，手机不需要也不能直连；3425（Magpie）仅当手机直接调 LLM 时才需要带 Bearer key 访问，平时用 DeepTutor 不必开放。**
- **新机复刻步骤**（Windows 新机）：
  1. 装同版本 EasyTier 2.7.2 Windows 版并安装为服务。
  2. 备份的 `..\EasyTier\config.toml` 拷到 `C:\ProgramData\EasyTier\config.toml`，只改三处：`instance_name`、`hostname` 改成新机器名；`ipv4` 改成没被占用的门牌号（现有 `.1`=旧电脑，`.2`=手机；新机建议 `.3`，若直接顶替退役旧机可保持 `.1`）。`network_name`、`network_secret`、5 个 peer、listeners、rpc_portal 原样保留。
  3. `Restart-Service easytier`，用 `easytier-cli node` / `peer` 确认虚拟 IP 与邻居。
  4. 防火墙放行 3782/8001 给 `10.126.126.0/24`（或只给手机 `.2`）。
  5. 手机端不用重装，浏览器地址换成 `http://<新机虚拟IP>:3782`。
- **Linux 云主机**：下载 EasyTier Linux x86_64，放到 `/usr/local/bin/easytier-core`，配置放 `/etc/easytier/config.toml`（同样改 `.3`），用 systemd 服务运行；云安全组**不要**对公网开放 3782/8001，只允许 `10.126.126.0/24` 或绑定虚拟网卡。它的公网 IP:11010 也可以作为自建 peer 加进 `[[peer]]`。
- 手机端当前访问地址：`http://10.126.126.1:3782`。

## 5. 迁移到 Linux 服务器 / 云主机（要点）

1. Linux x86_64、Python 3.12、uv、Node.js ≥ 22。按项目镜像大小另留虚拟环境、缓存和新索引空间。 同时安装 Git，执行 `git --version` 确认可用。学习补丁通过 `git apply` 安装。
2. 拷贝 `DeepTutor` 里的 `models/`、`data/`、`tools/`、`docs/`、`setup.json`、`embedding-setup.json`、`requirements.lock` 到 `/opt/deeptutor`（**不要**拷贝 Windows 的 `.venv`，也不建议直接用 Windows `requirements.lock` 安装）。
3. 安装与启动：
   ```bash
   cd /opt/deeptutor
   git --version
   uv venv --python 3.12 .venv
   uv pip install --python .venv/bin/python "deeptutor[full]==1.7.7"
   uv pip install --python .venv/bin/python sherpa-onnx==2.0.4 av fastembed
   .venv/bin/python tools/sync_deeptutor.py --apply
   .venv/bin/python tools/apply_voice.py --prepare
   # 分别启动 tools/embed_server.py、tools/stt_server.py 和 Web/API。
   ```
   用 systemd 托管 embedding 和 Web/API；把 `kb_config.json`/`metadata.json` 中 `C:\Users\31103\Desktop\DeepTutor` 换成 `/opt/deeptutor`（或删 `version-*` 重建索引）。
4. Linux 上通常没有原机的 Magpie，需把 `setup.json` 的 `llm.base_url` 改成公网可达的 OpenAI 兼容网关（并配好 key）。
5. EasyTier 按第 4 节 Linux 部分安装，防火墙用 ufw/nftables 限制来源为 EasyTier 网段。完整步骤和命令见 `DeepTutor\docs\迁移与备份指南.md` §3.2。

## 6. 通过 EasyTier 使用 DeepTutor 学习系统

- 打开手机/电脑上的 EasyTier，确认本机在虚拟内网里（电脑 `.1`、手机 `.2`）。
- 浏览器访问 `http://10.126.126.1:3782`，进入 DeepTutor Web；API 在 `http://10.126.126.1:8001`。
- 8 个库共 103 份入库文档。默认库为 `heat-final`。书籍和阅读区各有 17 本、3,683 页，通用工作区下有“全部原书”和五个专题资料组。Ⅱ-4 手册和图册保留原件及知识库文字版。具体书目和入库路径见项目 `data/资料索引.csv`、`data/入库索引.csv`。
  - 机械类分设 `mechanical-manufacturing`、`control-engineering`、`mechanical-design` 和 `interchangeability`。
  - 热工、考研数学一、大学生数学竞赛、个人成长与规划分别对应 `heat-final`、`kaoyan-math`、`math-competition` 和 `life-plan`。
  - 17 本书均带原版 PDF。考研数学一有 8 本书，另有一份考纲对比供检索。
- 电脑从 `http://127.0.0.1:3782/chat` 进入，首次录音允许麦克风。手机用 EasyTier 的 HTTP 地址时，话筒打开系统音频选择器，可选已有录音或使用系统提供的录音选项。每次最长 10 分钟、文件上限 25 MB。转文字服务类型为 VLLM，地址 `http://127.0.0.1:8791/v1`，模型 `sensevoice-small`。
- 命令行验证/检索（在项目目录）：
  ```powershell
  .\.venv\Scripts\deeptutor.exe kb list
  .\.venv\Scripts\deeptutor.exe kb search heat-final "孤立系统熵增原理是什么" --mode hybrid
  ```
- 本机服务端口：8790 embedding 和 8791 STT（仅本机）、3425 Magpie LLM 网关（本机 / 带 key 的内网）、8001 API、3782 Web。
- 如手机打不开：先 `easytier-cli peer` 看手机是否在线 → 看电脑 `Get-NetFirewallRule -DisplayName 'DeepTutor Web (EasyTier)'` 是否允许手机 IP → 看电脑 3782 是否监听；DeepTutor 启动失败可运行 `tools\healthcheck.ps1` 或查看 `data\logs\`。
- 如果 LLM 报错：先确认 Magpie 在运行（`http://127.0.0.1:3425`），或检查 `setup.json` 的网关与 key；如果检索报错：先确认 8790 的 embedding 服务在运行。

## 7. 以后怎么重新备份到 U 盘

- 电脑上的备份策略：**只在 U 盘保留备份，电脑不留自动周备份**（`DeepTutor Weekly Backup` 计划任务已停用；原 `Documents\DeepTutorBackup` 的旧 zip 已归档到 U 盘 `legacy-local-backups\`，本机目录已删除）。
- 插入带备份标记的 U 盘，在电脑上运行以下本机脚本。
  ```powershell
  powershell -ExecutionPolicy Bypass -File "C:\Users\31103\Desktop\DeepTutor\tools\backup_to_usb.ps1"
  ```
  或直接对助手说「重新备份到 U 盘」。
- 脚本先增量复制模型和学习资料，核对四个配套应用，再暂停网页与 API，同步项目镜像。重启后逐文件核验 SHA-256，检查 SQLite，成功后写入 `SHA256.json` 和 `BACKUP_INFO.txt`。若有 `SHA256.pending`，请核对脚本输出并重跑。
- 多块移动盘同时插入时可加 `-Drive D:` 指定目标盘。

## 8. 快速验收清单

- [ ] `Get-Service easytier` 运行中，`easytier-cli node` 显示正确虚拟 IP，`easytier-cli peer` 能看到手机。
- [ ] `http://127.0.0.1:8790/health`、`http://127.0.0.1:8001/api/system/status`、`http://127.0.0.1:3782/` 均 200。
- [ ] 本机 `http://127.0.0.1:8791/health` 正常。打开对话并用一段中文录音检查回填。
- [ ] `deeptutor kb list` 显示 8 个库 ready，`heat-final` 为默认。
- [ ] 手机经 EasyTier 访问 `http://10.126.126.1:3782` 正常，能问答。
- [ ] DeepTutor HealthCheck 含当前用户登录和每五分钟两个触发器，允许电池供电，最近一次结果为 0。Weekly Memory 启用，Weekly Backup 停用。
- [ ] 在书籍中打开武忠祥《高数基础篇》2027 版第 45 页。阅读检索“洛必达”可命中该页，印刷页为第 25 页。
