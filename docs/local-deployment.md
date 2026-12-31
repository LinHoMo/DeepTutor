# DeepTutor 本地部署与同步

个人学习版直接以 `Desktop\DeepTutor` 为唯一目录，基于官方 **v1.8.0** 提交（`79e90e92`，对应官方 `dev` 发布基线）的源码树构建，个人功能已在源码层面整合（版本标识 `1.8.0.dev0+linhomo`），包含阅读取材、数学一专项、章节精读、同考点再练、查原书、学习分类和 QQ 关联通道。不再需要给安装包打 1.7.7 补丁；旧的 1.7.7 补丁脚本与代码保留在 1.7.7 迁移快照 `Desktop\DeepTutorBackups\20261228-234851\DeepTutor` 中。[资料分类与维护规范](study-workflow.md)

**在部署目录恢复（单目录源码模式）**

唯一部署目录为 `C:\Users\31103\Desktop\DeepTutor`（生产数据 `data/` 与模型 `models/` 均在此目录内；`data/knowledge_bases/kb_config.json` 等文件记录了此绝对路径，因此不要随意改名或移动整个目录）。安装 Git、uv 和 Node.js（建议系统 Node `C:\Program Files\nodejs`）后：

```powershell
uv venv --python 3.12 .venv
uv pip install --python .venv/Scripts/python.exe -r requirements.lock
uv pip install --python .venv/Scripts/python.exe --no-deps -e .
uv pip install --python .venv/Scripts/python.exe "fastembed==0.10.0" "sherpa-onnx==2.0.4"
uv pip check --python .venv/Scripts/python.exe
./.venv/Scripts/deeptutor.exe module list
```

不要运行旧 1.7.7 的 `tools/sync_deeptutor.py` 或 `tools/apply_*.py`（这些脚本已不在 `tools/` 中）。个人版使用手动升级策略，在系统设置中关闭版本检查。需要合并官方新版本时，在本 Git 仓库上配置 `upstream=https://github.com/HKUDS/DeepTutor.git` 并基于本地分支（当前分支名 `dev`）做 Git merge / rebase，在源码层解决冲突。

回归测试使用本地回归套件（在隔离临时数据目录执行）：

```powershell
./.venv/Scripts/python.exe -m pytest tests/local_edition -p no:cacheprovider
```

前端是原生 React 源码整合（`web/components/personal-study/`、`web/components/learning/practice/Followup.tsx` 等），启动器通过 `npm run build` 自动构建到 `web/.next-deeptutor`（`source-production` 模式）。`npm run check:fast` 可运行前端契约、类型、单测与 i18n 检查。注意：计划任务 `DeepTutor HealthCheck` 已设置 `ExecutionTimeLimit=PT0S`、`StopOnIdleEnd=false`，避免前端构建被超时或空闲策略终止。

**运行服务**

把 `DEEPTUTOR_HOME` 指向部署根目录。设置、知识库、笔记和运行日志位于 `data/`，模型位于 `models/`。把 `setup.example.json` 和 `embedding-setup.example.json` 分别另存为本机配置 `setup.json` 和 `embedding-setup.json`，按实际模型和地址填写。使用前可用 `deeptutor config apply setup.json --check` 核对配置。

| 服务 | 本机入口 | 启动方式 |
|---|---|---|
| 向量检索 | 127.0.0.1 端口 8790 | 在虚拟环境运行 `python tools/embed_server.py`，默认使用 BAAI/bge-small-zh-v1.5 |
| 中文语音转写 | 127.0.0.1 端口 8791 | 将模型和词表放到 `models/sensevoice/`，运行 `python tools/stt_server.py` |
| Web 与 API | 端口 3782 和 8001 | 在部署目录运行 `./.venv/Scripts/deeptutor.exe start --detach --no-browser` |

向量和语音服务共用 `tools/idle_worker.py`。首次请求时加载模型，向量模型空闲 5 分钟、语音模型空闲 3 分钟后释放内存。服务继续监听，下次请求会重新加载。访问对应端口的 `/health` 可查看 `worker_active` 字段，值为 `false` 表示推理进程当前未运行。

语音服务需要 `model.int8.onnx` 和 `tokens.txt`，模型名称为 `sensevoice-small`。浏览器无法直接录音时，可以选择音频文件转写。网页前端已在源码中内置学习首页、阅读、书籍、精读和练习适配，随 `deeptutor start` 自动构建，无需再运行 `apply_voice.py` 或网页缓存补丁。

**知识中心**

知识库的显示名优先取 `display_name`，缺省时取描述“学科｜内容”中竖线前的学科，最后回退到库名。资料目录、对话请求和检索使用原有库标识。检查中文展示时，用“数一”筛选后打开详情，再从顶部菜单切换知识库。对话中的“资源 → 知识库”支持同样的搜索。

“查原书”通过 `GET /api/books/page-search` 搜索当前工作区已关联阅读材料的本地逐页书籍。输入原文关键词即可查页，英文忽略大小写。点击结果进入书籍对应页。扫描件的 OCR 可能误识别公式，核对算式时打开原图。导入资料时使用 `tools/import_books.py` 的原书、页号和来源映射。

后端补丁纳入了社区的中英混排检索与 Anki 强调符修复。PDF 续读适配了社区关于延迟恢复和主动翻页的处理。[阅读分词 #3856](https://github.com/HKUDS/DeepTutor/pull/3856) [Anki 导出 #3688](https://github.com/HKUDS/DeepTutor/pull/3688) [PDF 续读 #3790](https://github.com/HKUDS/DeepTutor/pull/3790)

**阅读与复测**

学习首页以当前工作区的真实记录为准。数学一提供 12 个考点、24 道原创单选题。提交后加入原生题库并安排复习，题目对应的原书页通过当前书架标题和关键词核验。导入的 PDF 支持页内预览。使用“添加学习模块”保留原页，生成结果另列。

英语视频课程已从本机 DeepTutor 移除：原「英语一」标签、首页英语课程卡片、课程视频/转写/进度接口以及 `data/user/workspace/timed_media/english-course` 播放缓存均不再提供。刘晓燕全程班视频仍保留在部署目录同级的原文件夹，用本机播放器自行观看，不进入 DeepTutor，也不产生学习记录。

外观设置可分别调整此浏览器电脑端和手机端的圆角、间距。QQ 私人通道在允许发送者列表使用 `@linked`，先在伙伴页选择“关联聊天账号”与“获取关联码”，由本人向机器人私聊发送完整指令。一次性码有效期 15 分钟。

在阅读工作区打开已就绪的资料，选择“章节精读”。书库中保留原阅读资料标识和物理页码的书籍也有此入口。“四问精读”按全景、思想、落地、边界生成讲解，分别展示原文、推导或补充。系统逐条核对原文，标出取样、缺失和未取样的位置。重开该章可继续阅读并导出 Markdown。原文改版或取样页的 OCR 更新后需重新生成。

“符号与考点”支持输入单个符号，先查本章，再从邻近位置查找。点“查看原文”可回到出处。考点保留原句语气，个人批注单独标明。

在练习中查看批改结果后，展开“同考点再练”。原题订正通过后，可独立作答同一学科和知识库范围内的未做客观题。借助提示答对只计辅助练习。无提示答对新题后，原题在 24 小时后进入每日复习，展开该入口可用另一道新题复测。缺题时按提示补充同考点题目。

**本机学习工具（StudyAI 与共享 MCP）**

数据库之外的建模、出图、视频与本地问答适配器独立放在 `C:\Users\31103\AppData\Local\StudyAI`，不随部署仓库发布。解释器为 `bridge-env\Scripts\python.exe`（3.12），入口 `study_local_mcp.py` 暴露 8 个工具：`study_status`、`study_service`、`study_local_chat`、`study_image`、`study_part`（blender / freecad）、`study_diagram`、`study_mesh`、`study_clip`。所有产物写入 `C:\Users\31103\Documents\StudyAI\<时间>-<标签>-<hex>\`，空闲时调用 `study_service('release_memory')` 让 Ollama 与 ComfyUI 释放显存（模型文件保留），下次调用按需重启。

工具经 Magpie 资源库以 hub 方式共享给三端。本机 Magpie 为 0.1.7905，注册一次即可：

```powershell
magpie.com library mcp add study-local "C:\Users\31103\AppData\Local\StudyAI\bridge-env\Scripts\python.exe" "C:\Users\31103\AppData\Local\StudyAI\study_local_mcp.py" 'agents=codex,dsh,deeptutor' --local
```

注册后三端从 `/mcp/magpie/hub/<agent>` 各自发现 8 个 `study-local__*` 工具。DeepTutor 只保留 `magpie` 桥接条目，不要再为同一脚本加 stdio 直连。模型与显存：Ollama 模型 `qwen3:1.7b`（127.0.0.1:11434，思考模型，短问答建议 max_tokens ≥256）；ComfyUI 0.50.0 + SD1.5（127.0.0.1:8188，离线单图）；FreeCAD 仅无头 freecadcmd（FCStd/STEP/STL），Blender 输出 BLEND/STL/PNG；图表由 mmdr 本地出 PNG；网格 STL/3MF 转 3MF 并回读面数；视频仅截取本地 MP4。验收记录见 `StudyAI\adapters-report.md`、`StudyAI\integration-mcp-report.md`，手机布局见 [手机布局交叉检查](mobile-cross-check.md)，可复跑脚本 `tools/mobile_cross_check.py`。

**源码改动**

从阅读工作区生成掌握路径时，默认按工作区顺序取材，接口也可显式选择资料。每次最多 100 份，超过时提示缩小范围。各份资料均分正文总字符预算，默认总计 24,000 字符，单份最多 4,000 字符。生成规划时按章节或分散页码取样，保留出处并标出采样缺口。逐章精读可按页码回到原文。普通笔记沿用前 20 条、每条 500 字符的限制。

题号识别参考 XAE-A-Xii 的 [#3895](https://github.com/HKUDS/DeepTutor/pull/3895)。复习间隔参考 clean99 的 [#4018](https://github.com/HKUDS/DeepTutor/pull/4018)，并兼容缺失时间的旧记录。多库出题适配了 greenhand-fjm 的 [#3917](https://github.com/HKUDS/DeepTutor/pull/3917) 中的知识库选择与来源处理。
