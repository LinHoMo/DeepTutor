# FunnelRead 2.0 架构（ARCHITECTURE）

> 依据：对 0.24.1 全量代码与两份真书数据的架构审计（见 MIGRATION.md 引用）。
> 宪章（宗旨与不变式）见 `CHARTER.md`；迁移分阶段计划见 `MIGRATION.md`。

## 一、总览：五层，依赖只向下

```
┌────────────────────────────────────────────────────────────────┐
│ clients（薄客户端）   CLI / Web / 移动 / agent harness / Obsidian │
├────────────────────────────────────────────────────────────────┤
│ projections（投影）   report-v1 / vault / pack / multi            │
│                       只渲染 JSON，不创作；Store 存指针            │
├────────────────────────────────────────────────────────────────┤
│ projects（项目）      PersonalProject：身份、布局、mine/ 保护      │
├────────────────────────────────────────────────────────────────┤
│ engine（阅读编排）    Session：定界→切批→逐章读→合并→装配→门禁→发布 │
│                       ReadingPort ←── 唯一向上依赖：注入执行体     │
├────────────────────────────────────────────────────────────────┤
│ core（知识内核）      ident / refs / contract / asset / prepare /  │
│                       gates / store：纯函数 + 数据模型，零 IO 假设  │
├────────────────────────────────────────────────────────────────┤
│ readers（执行体）     AgentReader / DeterministicReader / HumanReader │
│                       实现 ReadingPort，可插拔；不进内核依赖图       │
└────────────────────────────────────────────────────────────────┘
```

依赖规则（可用 import-linter 在 CI 强制）：

- `core` 不 import `engine/projects/readers/projections`（最底层，纯函数）；
- `engine` import `core`，**不 import 任何具体 reader**（只认 `ReadingPort`）；
- `readers` import `core` + `engine.port`（协议），不 import `engine.session`；
- `projects` import `core`；`projections` import `core` + `projects`；
- clients 只 import 顶层 API。

以上规则由 `tests/test_v2_layering.py` 用 AST 强制（不依赖额外依赖）。
两处真实违规就是这样被抓出并修掉的：`core/__init__` 曾向上 import 版本常量；
`engine/session` 曾直接 import 具体项目类型——现改为结构化协议 `ProjectLike`，
引擎对项目容器做依赖倒置，任何平台的项目对象都能驱动会话。

## 二、智能体解耦：ReadingPort

**这是整个架构最重要的一个决定。**

0.x 里"阅读者"是 SKILL.md 中的散文协议：换 harness 要重写提示词与流程，
"真实阅读"的保证散落在门禁脚本里。2.0 把边界收敛成一个四动作协议：

```python
class ReadingPort(Protocol):
    def read_chapter(self, task: ReadingTask) -> Brief: ...
    def propose_structure(self, text, source_id) -> list[dict]: ...
    def answer_question(self, question, asset_text) -> dict: ...
    def review_merge(self, proposal) -> dict: ...
```

分工表（机器做可判定的，模型做语义的）：

| 动作 | 谁做 | 内核防线 |
|---|---|---|
| 定界/锚点/切批/续读 | 引擎（纯函数） | — |
| 逐章精读 | reader（agent/人/规则） | claim 必带锚点，否则适配层丢弃 |
| 无标题切章 | reader 提议 | 连续覆盖校验，只重组不改写 |
| 跨章聚类 | 引擎（Jaccard 2-gram） | 只做减法：论点文本 = 首 claim 原句 |
| 合并复核 | reader | 不通过 = 不装配 |
| 引用/数字/契约/置信度 | core.gates | 违规 = 阻断发布 |

三个内置实现证明协议是真的：

- **DeterministicReader**：零模型调用，句级抽取原句。测试基线 + 离线兜底。
- **AgentReader**：注入 `runner(prompt) -> dict` 回调。换 harness = 换一个
  回调（十行内）；prompt 构造、无锚点 claim 防线、输出解析都在本仓库，
  跨 harness 一致。
- **HumanReader**：人写批注工作表（`### claim | …` + `refs:`），导入为
  Brief；缺锚点条目进 `rejected` 列表，透明呈现。

已验证：同一 S003 书在三种执行体下走完全流程，门禁全绿（见 tests）。

## 三、高性能低占用：三个具体机制

### 1. 进程内门禁（实测数字）

0.x：`run_checks.py --profile standard` = **16 个子进程**，每个重新 import、
重新读盘、重新解析同一份正文（verify_refs / verify_evidence / check_asset_quality
各解析一次 content.md），本机冷跑 21.3s。

2.0：`core.gates.run_gates(ctx, profile)` 是纯函数列表，进程内执行；
`AnchorIndex` 一次构建、全门禁共享。实测 S001（1499 锚点）：

```
load 1ms + anchors 10ms + gates 1ms = 13ms（core 档，1 解释器，0 子进程）
```

旧脚本作为外部适配器保留（见 MIGRATION），不删除、不并行维护第二套判定。

### 2. 内容寻址存储（Store）

`<project>/.funnelread/objects/<前2位>/<sha256前16位>` 存原始字节；
`links/<sid>/<name>` 存 `{"object": …, "meta": …}` 指针。
同一字节只存一份；报告/vault/pack 等可重建产物只登记指针。
原子写（tmp + rename）、可 GC（无 link 引用的对象回收）。
不用硬链接：FAT/exFAT/云盘/跨盘都不支持，对象存储是最低公分母。

### 3. 一次解析、可恢复会话

`ReadingSession.read()` 的进度落在 `reading/<sid>/progress.json`
（已完成章节列表）；中断后重跑只补未完成章节。换执行体重跑时旧简报
不冒充本次阅读（progress 记录 reader 类名）。定界变更（prepare）会清空
简报——锚点变了，旧痕迹作废，这是哈希链的必然要求。

## 四、多端复用：内核是库，不是脚本

0.x 的复用障碍（审计结论）：逻辑埋在 `main()`/argparse 里，门禁只能子进程
调用；46 处 `parents[]` 路径 bootstrap；硬编码 `packs/`、`project/`、
`reanalysis/`、`.obsidian/`；无 console entry points。

2.0 的答案：

- **core/engine/projects 是可 import 的库**。任何 Python 宿主（Web 后端、
  notebook、另一个 agent harness）直接 `ReadingSession(...).read()`，
  拿到结构化 `SessionResult` / `GateReport`，不用解析 stdout。
- **路径全部项目相对**。`PersonalProject.path(...)` 是唯一路径构造点；
  没有仓库根、没有环境变量依赖（`FUNNELREAD_RESULTS` 只是 CLI 便捷层）。
- **投影是适配器**。新增端 = 新增一个投影实现（读 asset JSON → 渲染目标
  格式 → Store 登记指针），内核零改动。
- **协议即契约**。`ReadingPort` 的 prompt/返回结构有 JSON schema 说明
  （`readers/agent.py` 的 `BRIEF_FORMAT`），非 Python 的 harness 也能实现。

## 五、个人项目的处理与排布

```
<project>/                     # 一个项目 = 一个自包含阅读工作区，可整目录搬迁
  project.json                 # 身份：title/slug/sources/scope/status（可手改状态）
  sources/                     # 原始材料 + 登记（sha256；登记进 project.json）
  extracted/<sid|slug>/        # 定界层（与 0.x 五文件格式逐字段兼容；按 manifest 发现）
  reading/<sid>/               # plan/briefs/progress/disposition/merge
  asset/<sid>.json             # 知识真源（schema 1.3）
  gates/                       # 门禁记录（含 asset_sha256 绑定）
  releases/<sid>/vN.json       # 不可变发布清单 + best.json
  projections/                 # report/vault/pack（Store 指针，可重建）
  mine/                        # 个人层：00 书架 / 01 批注 / 02 MOC
  .funnelread/                 # Store：objects/ + links/
```

一个项目可含多个来源（`sources` 是列表）：一本书，或同主题几本书 + 它们的整合。
沿用 0.x vault 布局的项目，个人层映射到既有 `obsidian/个人层/`，并保留
`single/ multi/ quality/ reanalysis/ obsidian/` 作为兼容子树——它们仍是合法 results-dir。

排布规则：

1. **两命名空间铁律**：生成器只写 `extracted/reading/asset/gates/releases/
   projections`；`mine/` 只在 create 时放模板，之后任何工具不碰。
   （继承 0.x `个人层/` 的 no-overwrite 策略，升级为目录级隔离。）
2. **可移植**：`project.json` 与所有内部引用都是项目相对路径；
   拷贝目录即迁移，无绝对路径、无仓库假设。
3. **生命周期**：`inbox → reading → read → archived` 是 `project.json`
   的可手改状态字段，不被生成器覆盖。
4. **类别降级为标签**：`tags` 承载分类；跨来源整合与跨项目 MOC 走投影层。
5. **收编只加不动**：`projects/migrate.adopt_category()` 给既有类别目录加身份层，
   前后哈希比对，任何字节改动即回滚。

## 五之二、锚点保真（重建的唯一正确方式）

重建章节结构必须**逐字沿用 `content.md` 的权威标记**（`core.prepare.from_markers`），
不能按标题重新推导。实测教训：S002 有 151 个章标记、其中 143 章有正文，
按标题重新推导会丢掉无独立标题行的章，并让段落编号与既有资产引用错位。
三本真书验证：锚点集合与标记集合完全相等（S001 1499、S002 271、S003 45）。

## 六、与 0.x 的关系

- **兼容读取**：2.0 直接读 0.x 提取层（已验证 S003 huozhi：7 章 51 段、
  model_section_map 结构原样重建）；schema 1.0–1.3 资产可读可校验。
- **0.x 引擎已收编为 `funnelread/toolchain/`**：旧 `scripts/` 台面撤掉，
  摄取（PDF/OCR/vision）、投影（report/vault/pack）、验证（golden/盲评）、
  发布链全部成为包内模块。
- **只有一套界面**：`python -m funnelread tool run <name>` 覆盖全部 54 个工具；
  文档不再直调脚本路径（从 60 处降为 0）。toolchain 是实现层，不是第二套入口。
- **重复实现已清掉**：兼容 shim 删除；8 处各写一遍的 sha256 收敛到
  `core.store` 唯一定义（大写、流式），比较处大小写无关以兼容历史记录。
- **迁移是分阶段的**（MIGRATION.md）：先立内核与协议（已完成），再迁
  投影器与摄取链，最后废弃双实现。任何阶段旧路径保持可用。

## 七、已交付与待办

**已交付**：core 8 模块、engine 7 模块、readers 3 实现、projects 布局与收编、
Store、CLI、report-v1 投影；0.x 引擎收编为 toolchain 并去重；
三执行体端到端验证；进程内门禁基准（13ms/1499 锚点）；
两本真书收编后 audit 门禁逐项不变（investing 23/23、classics 19/19）；
全套 456 项测试通过。

**待办（按 MIGRATION.md）**：vault/pack 投影接入、摄取链桥接进会话、
import-linter CI、门禁判定收敛到 core.gates 唯一实现。
