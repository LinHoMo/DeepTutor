# DeepTutor 协作台账

**2026-12-28 个人学习版**

正式入口为 [阿衡](http://127.0.0.1:3782/partners/aheng) 和 [学习首页](http://127.0.0.1:3782/learning)。QQ 已关联，Codex 和 DSH 连接已实测。临时验收服务已退出。学习记录、书架和沉浸式阅读使用同一份个人分类。[项目规范](docs/study-workflow.md)

按实时书架核对，考研数学一 8 本、机械设计 5 本、大学生数学竞赛 4 本，合计 17 本、3,683 页。全部原书及五个专题资料组已核对。资料索引和入库索引的 406 份原件、103 份文档通过 SHA-256 复验，Ⅱ-4 两份 PDF 仅保留原件和知识库文字版索引。51 次原版分段读取与文件逐字节相符。已同步本机说明和两份恢复指南。

本机历史周备份目录在桌面和文档中均已不存在。精读工具下两个历史目录共 12 个文件、1,785,972 字节，其中 10 个文件在精读库找不到同内容副本，提取恢复脚本仍引用其中一个目录。另两份与在用文件相同的 S001、S002 处置记录合计 26,504 字节，待确认。已清理 0 字节。另有三个历史 ZIP 由汇总会话负责处置。U 盘由原备份流程单独处理。

公开版本以个人仓库为父提交，保留运行补丁、通用脚本、测试和许可。当前候选 192 个文件，移出当前版本的 6,069 条路径待确认。运行数据、私人配置及台账仅在本机。原始基线和历次交接如下。

**2026-12-28 共享工具与适配器（study-local）**

Magpie 已在 0.1.7905 下注册本机共享 MCP 工具 study-local。适配器环境与脚本在 `C:\Users\31103\AppData\Local\StudyAI`，解释器 `bridge-env\Scripts\python.exe`（3.12.14），脚本 `study_local_mcp.py` 提供 8 个工具：study_status、study_service、study_local_chat、study_image、study_part（blender/freecad）、study_diagram、study_mesh、study_clip。产物统一落在 `C:\Users\31103\Documents\StudyAI\<时间>-<标签>-<hex>\`。注册命令为 `magpie.com library mcp add study-local "<StudyAI>\bridge-env\Scripts\python.exe" "<StudyAI>\study_local_mcp.py" 'agents=codex,dsh,deeptutor' --local`，经 hub 路由 `/mcp/magpie/hub/<agent>` 分发。

- 三端发现：codex、dsh、deeptutor 各列出 8 个 study-local 工具（`integration-check.py` 的 mcp_check 全过）；三端真实调用 study_status 返回一致，经 deeptutor 路由真实调用 study_diagram 产出 `.mmd` 与 15,364 字节 PNG。报告 `StudyAI\integration-mcp-report.md`。
- 适配器验收：修复 Blender B1/B2，新建 `freecad/run.py`（freecadcmd 无头宏，FCStd/STEP/STL）与 `extras/render.py`（mmdr 出图、STL/3MF 解析与 lib3mf 回读），修 extras 发布路径与 `study_local_mcp.py` 的 run_job 子进程句柄隔离，8 个工具经真实 MCP stdio 全部通过；release_memory 后 GPU 0 MiB、Ollama `/api/ps` 为空，ComfyUI 冷启动 25.3 秒。报告 `StudyAI\adapters-report.md`。
- 手机/桌面布局交叉检查：既有 4 项检查全过，新增 `tools/mobile_cross_check.py`（350 条 CSS 规则、10 个快照、5 个端点 200）0 阻塞，未改前端源码。报告 `docs/mobile-cross-check.md`。
- 按需启动与释放：study_service 支持 start_ollama、start_comfyui、release_memory；ComfyUI 队列空闲时 POST /free，Ollama keep_alive 0，模型文件保留。FreeCAD 仅无头建模，SD1.5 仅离线单图，网格不做重拓扑，视频仅截取本地 MP4。
- 未决：DeepTutor 若以非 admin 账号登录，需在其 grant 的 `mcp_tools` 授权工具名或在 `workspace_mcp` 加 `deployment:magpie`（本机 grants/users 为空，未改动）；`magpie library` 文本列表省略 dsh（存储与路由均含 dsh，实测可调用）；`study_records.css` 两个未命名 `@container` 与分类搜索仅空格时“全部”被隐藏（软问题）待真实浏览器确认。

2026-12-27。统筹负责 GitHub、本机代码、部署和服务验证。本机整理对话统一调度 U 盘更新。

| 工作 | 负责对话 | 状态 | 产出与验收 |
|---|---|---|---|
| 社区版本与 FunnelRead 调研 | 桌面调研 | 已交付 | [社区教材阅读与备考改造调研](docs/社区教材阅读与备考改造调研.md) 及 BUGS.md 的 R 系列复现已交接。 |
| 知识库、书籍、OCR、工作区、语音与备份 | 本机整理 | 已交付 | 20:49:59 第一轮数据快照已核验。盘内路径调整后清单为 25,605 个文件。后续更新以 D 盘 Backup/DeepTutorBackup 下的 BACKUP_INFO.txt 和 SHA256.json 为准。 |
| GitHub 与部署同步 | 统筹 | 补丁已部署，28 本已核验 | 共享文件已比对。重启后读取运行中的接口定义，资料上限已更新到 100 份。Web、API、向量检索和语音服务均返回 200。 |
| 模型空闲内存回收 | 电脑性能优化 | 已交接 | 已纳入第一轮数据快照。向量和语音模型按需加载，分别空闲 5 分钟、3 分钟后释放。统筹已集成四个服务与同步脚本。 |

**同步和恢复**

以 HKUDS/DeepTutor 主线 37d9d98 和发行版 1.7.7 为基准。个人仓库的 [04c76c6](https://github.com/LinHoMo/DeepTutor/commit/04c76c601e83d890f831a4dd290f922aad384307)、[3ce80a2](https://github.com/LinHoMo/DeepTutor/commit/3ce80a2ac3956a06506ca0a722728998b45cf240)、[945975c](https://github.com/LinHoMo/DeepTutor/commit/945975cdd1e66e641389677e85a97ec7b0c42382) 依次对应本机部署提交 e43dde3、dae2add、9343aac。两边历史独立。公共源码、测试和通用工具按路径集成，运行数据、模型、私人文档及本机配置留在本地。

装完锁定依赖后，依次运行 `./.venv/Scripts/python.exe tools/sync_deeptutor.py --apply` 和 `./.venv/Scripts/python.exe tools/apply_voice.py --prepare`。使用 `--upstream` 查看官方变动，使用 `--github` 比对个人仓库的共享文件。详见[部署指南](docs/local-deployment.md)。

第一轮的空闲回收提交 [3eefec4](https://github.com/LinHoMo/DeepTutor/commit/3eefec474cadfbe64525337c70a774594210deb5) 对应本机 aa58526。第一轮安装了 8 个补丁文件，259 项回归通过。28 本正反顺序、九讲原页、多库检索、单位识别与复习间隔的结果见 [BUGS.md](BUGS.md)。

本机按数学一、英语一整理后，已逐份核验[资料索引](data/资料索引.csv)的 406 份原件和[入库索引](data/入库索引.csv)的 103 份文档。书籍与阅读区共 17 本、3,683 页，均可打开原版 PDF。

考研数学库 `kaoyan-math` 的 `version-4` 收录 9 份文档，共 2,567 个文本块。已核对 8 本书的 1,602 页，并用洛必达法则、矩阵特征值与特征向量复测混合检索。桌面刘晓燕课程移除两节英二专项后剩 322 节。

**第二轮交付**

个人仓库 [35a45b8](https://github.com/LinHoMo/DeepTutor/commit/35a45b8dc6231d86b81cc1e3ee45154fe97822d0) 对应本机 afbe1b6。公开提交包含 24 个通用文件。14 个补丁文件已部署，1,231 个文件比对一致，安装版 131 项回归通过。上游 main 仍在 37d9d98。#4018、#3895 与 #3917 仍开放，#2469、#3843、#3840 已并入 dev。

| 分工 | 交付 | 已验证结果 |
|---|---|---|
| 教材精读 | 章节划分、四问和缓存 | 自编样章真实生成，原文逐条核验。OCR 更新、缓存损坏和跨账号隔离均已验证。 |
| 跨页证据 | 符号、考点及本机精读工具 | 高数第 22 页查 D 跳转至第 83 页。旧库可增量重读、合并、审计和导出。 |
| 备考复测 | 同考点练习和本机建库命令 | 原题订正、独立答题、隔日复测分别记录。用真实 235 页教材建库，八项审计通过。 |
| 统筹 | 阅读与书库入口、每日队列、资料迁移和 DSH | 28 本共 5,588 页的 526 个区段连续覆盖。已核验窄屏、重读、Markdown 下载与三阶段练习。 |

**精读库交接**

个人资料位于 [data/close_reading](data/close_reading/)，两个旧项目共 1,911 个文件，另有能力包 47 个文件及 5 份来源与历史说明。精读库命令见[本机迁移说明](tools/close_reading/MIGRATION.md)。旧版局部重读会生成单独草稿。历史证据复核项见 [BUGS.md](BUGS.md)。

桌面 FunnelRead 仓库已删除，删除后校验项目与能力包逐文件一致，DSH 的 10 项工具通过。GitHub 初次删除请求返回 403。12 月 27 日晚复核时，账号可见仓库中按原名称和仓库编号均无匹配，永久删除状态待确认。第二轮已将精读库 1,963 个文件、工具及 DSH 插件纳入项目镜像。五个应用分别存放在 U 盘 Backup 下。查验本轮结果请看 DeepTutorBackup/BACKUP_INFO.txt、DeepTutorBackup/SHA256.json 和上级 files.json。
