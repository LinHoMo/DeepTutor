# DeepTutor 本地部署与接入（2026-12-26 更新）

部署根目录：`C:\Users\31103\Desktop\DeepTutor`（已从 `Program\DeepTutor` 迁移到此，以下路径均已按新位置更新）。

## 组成

| 项目 | 位置 / 版本 |
|---|---|
| DeepTutor 本体 | `deeptutor[full]` 1.7.7，装在 `.venv`（CPython 3.12.14，由 uv 创建） |
| CLI 可执行文件 | `.venv\Scripts\deeptutor.exe` |
| 运行数据（DEEPTUTOR_HOME） | 本目录 `data\` |
| 本地向量服务 | `tools\embed_server.py`，监听 `127.0.0.1:8790`，模型缓存在 `models\fastembed` |
| 重排模型 | `models\bge-reranker-base`（BAAI/bge-reranker-base，本地 CrossEncoder） |
| DSH 插件 | npm `dsh-deeptutor` 0.4.0，注册在 `desktop` profile 的 bundles |
| 插件附带技能 | `~\.dsh\skills\deeptutor`、`~\.dsh\skills\html-doc` |
| 其他 agent 用的 MCP | 全局 npm `dsh-deeptutor` 0.4.0（`dsh-deeptutor-mcp`） |

## 模型适配（magpie 路由组）

DeepTutor 走 OpenAI 兼容接口，复用本机 magpie 网关：

- provider：`custom`，api_format `openai_chat`
- base_url：`http://127.0.0.1:3425/v1`
- model：`group/deepseek`（magpie 的「性价比」路由组，free-cheap；DSH 和 Codex 用的是同一组）
- 凭据：`setup.json` 只写环境变量名 `DEEPTUTOR_SETUP_LLM_KEY`，key 已由 `deeptutor config apply` 存入 DeepTutor 自己的私有设置

之前误配为 `auto/deepseek-v4.1-flash`（auto 组只有 workbuddy/trae 三家成员），2026-12-26 已改为 `group/deepseek`；magpie 路由日志确认 DeepTutor 的请求（agent=AsyncOpenAI）现在命中 `group/deepseek`，实际由 sensenova 等成员承接。

需要重新应用时（先在当前终端把 `DEEPTUTOR_SETUP_LLM_KEY` 设成网关 key）：

```powershell
deeptutor config apply setup.json --check
deeptutor config apply setup.json
```

magpie 网关需要保持运行，否则模型调用会失败。

## magpie 给手机 DSH Go 用（EasyTier）

- magpie 网关监听 `[::]:3425`，配置 `lan: true`。非回环地址必须带 Bearer key（无 key 返回 401）；本机回环免 key，所以本机 DSH 的 6 位环境变量 key 只在本机有效。
- `~\.config\magpie\caller-keys.json` 里已有 `redmi-k90-agent` 这个调用方 key，实测经 EasyTier 地址调用成功（HTTP 200，回复「收到」）。
- 手机 DSH Go 填：base URL `http://10.126.126.1:3425/v1`，API key 用 magpie 面板里 `redmi-k90-agent` 对应的 secret，模型 `group/deepseek`（或 `/v1/models` 列出的其他 id）。
- 防火墙规则 `Magpie Gateway (EasyTier)` 已收敛：仅允许远程 `10.126.126.2` 访问 TCP 3425（EasyTier 网段除本机 .1 外的 ARP 动态邻居即手机 IP）。该规则 2026-12-26 重建，持久化生效。
- DeepTutor 的 `DeepTutor Web (EasyTier)` / `DeepTutor API (EasyTier)` 两条规则未动，仍为 `10.126.126.0/24`。
- 如果手机实际虚拟 IP 不是 `10.126.126.2`，手机访问 3425 会被挡；把实际 IP 加进该规则的 RemoteAddress 即可（或告诉我来改）。

## 本地向量模型（支撑 knowledge base / RAG）

- 模型：`BAAI/bge-small-zh-v1.5`，512 维，fastembed 0.10.0 加载，已下载到 `models\fastembed`
- 服务：`tools\embed_server.py`（OpenAI 兼容 `POST /v1/embeddings`，`GET /health`）
- 配置：`embedding-setup.json` 已 apply；`config show` 中 embedding 为 configured（provider vllm/local，dimension 512）
- 自启动：`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\DeepTutorEmbedding.vbs`（登录后以 pythonw 隐藏启动）
- 手动启动：`.\.venv\Scripts\pythonw.exe .\tools\embed_server.py`
- 2026-12-26 修复：pythonw 下 `sys.stdout/stderr` 为 None，原 `log_message`/`print` 会抛错导致空响应；已加保护，并用 Startup VBS 重启验证 `/health` 200
- 若 8790 没在监听，`deeptutor kb search` 会失败，先启动它再试

## 已写入的用户环境变量

- `DEEPTUTOR_LOCAL_BIN` = `C:\Users\31103\Desktop\DeepTutor\.venv\Scripts\deeptutor.exe`
- `DEEPTUTOR_HOME` = `C:\Users\31103\Desktop\DeepTutor`
- 用户 PATH：原 `Program\DeepTutor\.venv\Scripts` 条目已替换为 `C:\Users\31103\Desktop\DeepTutor\.venv\Scripts`
- 迁移后如旧进程还拿着旧路径：在 `C:\Users\31103\.local\bin\deeptutor.cmd` 放了 PATH 桥（设置 `DEEPTUTOR_HOME` 后转调新 exe），让还没重启的 DSH 当场可用；完整重启 DSH 后走 `DEEPTUTOR_LOCAL_BIN`，这个桥可以删

## 其他 agent 的 MCP 接入

三处都已注册同一个 stdio MCP server（`node C:\Users\31103\AppData\Roaming\npm\node_modules\dsh-deeptutor\lib\mcp-main.js`，env 都给了 `DEEPTUTOR_LOCAL_BIN` / `DEEPTUTOR_HOME`）：

- Claude Code：`~\.claude.json` 的 `mcpServers.deeptutor`（user scope）
- Codex：`~\.codex\config.toml` 的 `[mcp_servers.deeptutor]`
- opencode：`~\.config\opencode\opencode.json` 的 `mcp.servers.deeptutor`

任一 agent 里应能看到 `deeptutor_run` / `deeptutor_kb` / `deeptutor_note` / `deeptutor_cli` 四个工具。DSH 会话里已实测 `deeptutor_kb action=list` 返回 life-plan。

## 个人成长与规划 → life-plan 知识库

源目录：`C:\Users\31103\Desktop\Program\个人成长与规划`（只读引用，未改动原档案）

- 已建 DeepTutor knowledge base：`life-plan`（is_default: true，19 篇，status ready，embedding ready）
- 入选范围：`00_换账号`、`10_个人资料`、`20_专题规划`、`30_经历与作品`、`40_决策与复盘`、`50_资料来源` 的带 `档案` 标记笔记与两份 CSV，加 `先读我.md`
- 明确排除：`80_私密原件`（身份与原始成绩单）、`60_待整理`、`90_维护`（界面/模板）、`AGENTS.md`
- DeepTutor 会把入选文档复制到 `data\knowledge_bases\life-plan\raw\`（本地明文，和档案同机保管）
- 使用：`deeptutor_kb action=search kb=life-plan query=...`，或 `deeptutor_run` 带 `kbs:["life-plan"]`
- 源档案更新后：`deeptutor kb add life-plan --doc <改过的文件>` 重新灌入（未改动源目录）

## 文档解析扩展（2026-12-26 安装）

- 已装 `deeptutor[parse]==1.7.7`：`parser-docling`、`parser-liteparse`、`parser-markitdown`、`parser-pymupdf4llm` 全部 ready
- 已装 `deeptutor[math-animator]==1.7.7`（manim 0.22.1、deeptutor-renderer-manim 1.7.7）：`renderer-manim` ready，`deeptutor module list` 25/25 ready
- `agents.yaml` 的 `plugins.math_animator.max_tokens` 从 12000 提到 65536：默认预算下推理模型把 token 全花在思维链上导致代码 JSON 被截断（3 次重试后报 `GeneratedCodeOutputError`）；提高后 `deeptutor run math_animator "..."` 成功生成约 27 秒 720p30 教学动画 MP4（约 0.68 MB，位于 `data\user\workspaces\...\outputs\math_animator\...\TangentSlopeScene.mp4`），画面审查通过
- 依赖检查 `uv pip check` 通过

## 搜索渠道（全部免费/无 key）

`data\user\settings\model_catalog.json` 的 `services.search.profiles` 已配置三个，按顺序构成失败回落链：

1. `webrouter`（当前 active）：WebRouter 无 key 聚合，实测 1.9 秒返回 3 条引用
2. `duckduckgo`：无 key，个别中文查询可能返回空结果，此时自动回落 webrouter
3. `searxng`：base_url `https://searxng.world`（公共实例），实测可返回结果；公共实例可用性不保证

`search_fallback_candidates("webrouter")` 实测为 `['duckduckgo', 'searxng']`。付费/需 key 的 Brave、Tavily、Jina、Serper、Bocha、智谱、千帆、阿里云 IQS、DeepSeek、SpecStream 等暂未配置。

## RAG 调优（2026-12-26）

- `query_rewrite.json`：`enabled: true`，`strategy: standalone`，`timeout_seconds: 20`，`min_query_chars: 6`，`model: ""`（用默认 LLM，即 group/deepseek）。实测「我最想冲哪所学校」被改写为「我最想冲刺的学校是哪所 目标院校」，耗时约 3.2 秒，无错误
- `llamaindex.json`：`retrieval_profile: hybrid`，`top_k: 5`，`reranker_model: C:\Users\31103\Desktop\DeepTutor\models\bge-reranker-base`，`rerank_top_k: 20`
- 已装 `deeptutor[rag-rerank]==1.7.7`（sentence-transformers 5.7.0）；reranker 由独立 worker 子进程加载，首次查询需加载模型（CLI 单次查询约 30-40 秒，服务进程内会复用）
- 实测 `deeptutor kb search life-plan ... --mode hybrid` 成功返回带 query_rewrite 记录的结果

## 图像生成（2026-12-26）

- `model_catalog.json` 的 `services.imagegen` 已配置 profile `imagegen-profile-magpie`：binding `custom`（OpenAI 兼容 Images API），base_url `http://127.0.0.1:3425/v1`，api_key `magpie`，model `loomy/doubao-seedream-5.5`，request_timeout 180 秒
- Magpie 的 `/v1/images/generations` 自动路由到 `loomy/doubao-seedream-5.5`（火山 Seedream），返回图片 URL 后由 DeepTutor 下载为字节
- 实测 `generate_image("A simple red apple ...")` 返回 1 张 PNG（约 3.46 MB），耗时约 11.9 秒
- 注意：Magpie 的图片接口不接受 `512x512` 尺寸参数（会 400），DeepTutor 配置里 size/quality/style 留空即用默认尺寸
- 语音（TTS/STT）按需保持未配置

## 记忆（2026-12-26 生成）

- 通过运行中服务的 `/api/memory/runs/start` 对已有 trace 做了整合：
  - L2 chat：4 条（升学目标、未录取秋招打算、回复长度偏好等）
  - L2 kb：1 条（life-plan 知识库）
  - L3 recent：4 条，L3 profile：3 条，L3 scope：5 条
- L3 preferences 由对话中的 `write_memory` 工具写入，不参与 consolidator update，当前为空属正常
- 记忆内容是从现有测试对话提炼的，后续真实使用会继续累积；可在 Web 的 Memory 页面查看/更新/清理

## 使用

```powershell
deeptutor doctor --online
deeptutor run chat "用一句话解释傅里叶变换" --language zh --format json
deeptutor start            # 启动 DeepTutor Web（后端 8001，前端 3782）
```

DSH 侧四个工具：

- `deeptutor_run`：跑学习能力（deep_solve / deep_question / deep_research / chat / mastery_path / visualize 等），可带 `kbs:["life-plan"]`
- `deeptutor_kb`：列出、检索知识库
- `deeptutor_note`：归档学习笔记
- `deeptutor_cli`：其余 DeepTutor CLI 命令（读类直接跑，写类需 confirm）

## 验证记录（2026-12-25 迁移后）

- 迁移后重建 `.venv`（uv trampoline 嵌旧路径会报 canonicalize 错，已 `uv venv --clear` 重装 `deeptutor[full]`）
- 修复 `data\user\.runtime\workspaces.sqlite3` 里两条仍指向 Program 的 workspace 行（System/General workspace），`deeptutor run chat` 从 “The selected workspace folder does not exist.” 恢复为成功
- `deeptutor doctor --online`：LLM 配置、凭据、端点、存储、RAG prerequisites、模型响应全部 PASS（模型显示 group/deepseek）
- `deeptutor kb search life-plan "..."` / `deeptutor_run chat ... kbs:["life-plan"]`：返回基于档案的答案
- DSH 内 `deeptutor_kb action=list` → 返回 life-plan（19 篇、ready、default）
- DSH 内 `deeptutor_run`（chat + kbs:["life-plan"]）→ 答“上海交通大学（上交）”
- 2026-12-26 重启 DeepTutor Web 后 `/api/system/status`：llm group/deepseek、embeddings configured、search webrouter
- 全盘扫描 `data\` 无旧 `Program\DeepTutor` 路径残留（除本 README 的历史记录文字）
