# DeepTutor 本地部署与同步

本仓库基于 HKUDS/DeepTutor 的 v1.7.7，包含阅读取材、出题和复习调度的改动。源码安装直接使用仓库中的 Python 文件。Windows 部署可用下列步骤重建虚拟环境并应用同一份改动。

**在部署目录恢复**

安装 Git、uv 和 Node.js，在包含 `requirements.lock` 和 `tools` 的目录打开 PowerShell。先停止正在使用该环境的 DeepTutor 后端。首次创建环境时执行第一行，已有 Python 3.12 环境可从第二行开始。

```powershell
uv venv --python 3.12 .venv
uv pip install --python .venv/Scripts/python.exe -r requirements.lock
./.venv/Scripts/python.exe tools/sync_deeptutor.py --apply
./.venv/Scripts/python.exe tools/apply_voice.py --prepare
uv pip check --python .venv/Scripts/python.exe
./.venv/Scripts/deeptutor.exe module list
```

同步工具逐个核对版本和文件内容。已安装的改动自动跳过，遇到未知改动会列出冲突文件。升级发行版前需在新版本上重做差异核对。安装 GitHub CLI 后，运行 `./.venv/Scripts/python.exe tools/sync_deeptutor.py --github` 可查看个人仓库落后官方主线的提交数，并比对安装包源码和共享文件。

**运行服务**

把 `DEEPTUTOR_HOME` 指向部署根目录。设置、知识库、笔记和运行日志位于 `data/`，模型位于 `models/`。这两个目录随本机备份迁移。公开仓库中的 `setup.json` 和 `embedding-setup.json` 是配置样例，按实际模型和地址填写。使用前可用 `deeptutor config apply setup.json --check` 核对配置。

| 服务 | 本机入口 | 启动方式 |
|---|---|---|
| 向量检索 | 127.0.0.1 端口 8790 | 在虚拟环境运行 `python tools/embed_server.py`，默认使用 BAAI/bge-small-zh-v1.5 |
| 中文语音转写 | 127.0.0.1 端口 8791 | 将模型和词表放到 `models/sensevoice/`，运行 `python tools/stt_server.py` |
| Web 与 API | 端口 3782 和 8001 | 在部署目录运行 `./.venv/Scripts/deeptutor.exe start --detach --no-browser` |

向量和语音服务共用 `tools/idle_worker.py`。首次请求时加载模型，向量模型空闲 5 分钟、语音模型空闲 3 分钟后释放内存。服务继续监听，下次请求会重新加载。访问对应端口的 `/health` 可查看 `worker_active` 字段，值为 `false` 表示推理进程当前未运行。

语音服务需要 `model.int8.onnx` 和 `tokens.txt`，模型名称为 `sensevoice-small`。浏览器无法直接录音时，可以选择音频文件转写。打包版 1.7.7 的 `apply_voice.py --prepare` 会同时准备语音、阅读、书籍和练习页面。变更端口、登录设置或重建网页缓存后，再运行该命令并启动 Web。

**阅读与复测**

在阅读工作区打开已就绪的资料，选择“章节精读”。书库中保留原阅读资料标识和物理页码的书籍也有此入口。“四问精读”按全景、思想、落地、边界生成讲解，分别展示原文、推导或补充。系统逐条核对原文，标出取样、缺失和未取样的位置。重开该章可继续阅读并导出 Markdown。原文改版或取样页的 OCR 更新后需重新生成。

“符号与考点”支持输入单个符号，先查本章，再从邻近位置查找。点“查看原文”可回到出处。考点保留原句语气，个人批注单独标明。

在练习中查看批改结果后，展开“同考点再练”。原题订正通过后，可独立作答同一学科和知识库范围内的未做客观题。借助提示答对只计辅助练习。无提示答对新题后，原题在 24 小时后进入每日复习，展开该入口可用另一道新题复测。缺题时按提示补充同考点题目。

**源码改动**

从阅读工作区生成掌握路径时，默认按工作区顺序取材，接口也可显式选择资料。每次最多 100 份，超过时提示缩小范围。各份资料均分正文总字符预算，默认总计 24,000 字符，单份最多 4,000 字符。生成规划时按章节或分散页码取样，保留出处并标出采样缺口。逐章精读可按页码回到原文。普通笔记沿用前 20 条、每条 500 字符的限制。

题号识别参考 XAE-A-Xii 的 [#3895](https://github.com/HKUDS/DeepTutor/pull/3895)。复习间隔参考 clean99 的 [#4018](https://github.com/HKUDS/DeepTutor/pull/4018)，并兼容缺失时间的旧记录。多库出题适配了 greenhand-fjm 的 [#3917](https://github.com/HKUDS/DeepTutor/pull/3917) 中的知识库选择与来源处理。
