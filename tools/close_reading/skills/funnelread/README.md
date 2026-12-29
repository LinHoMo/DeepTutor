# FunnelRead 便携 Agent Skill

> 证据优先的精读方法，**零运行时依赖**。任何读 `SKILL.md` 的 Agent
> （Claude Code、Codex、Cursor、Gemini CLI、OpenCode、Windsurf、Kimi、Qwen Code……）
> 用自己现有的文件与网页工具就能执行。

## 装

从 DeepTutor 的 `tools/close_reading` 复制整个技能目录。

```bash
cp -r skills/funnelread ~/.claude/skills/funnelread
# 或你所用 Agent 的 skills 目录
```

## 验证装对了

```bash
python skills/funnelread/selfcheck.py
```

自检脚本**只用标准库**——它验证的正是"不需要安装任何东西"。

## 用

装好后直接对 Agent 说：

> 精读这本 `book.epub`，每条观点都要能回到原文核对

Agent 会按 `SKILL.md` 的六步执行：读入定界 → 声明范围 → 逐章精读 →
跨章合并 → 分层标注 → 自检。

## 便携版 vs 完整版

| | 便携版（本目录） | 完整版（`pip install .`） |
|---|---|---|
| 依赖 | 无（Agent 自带能力） | Python 3.10+ |
| 门禁 | Agent 按自检清单逐项核对 | `funnelread gate` 机器判定（进程内 13ms） |
| 增量重读 | 无 | `run --only-chapters` |
| 多端投影 | Agent 手写 Markdown | report-v1 / Obsidian vault / HTML / 能力包 |
| 可复现 | 取决于 Agent | 简报落盘、可对比不同执行体 |
| 适用 | 单次精读、快速验证 | 长期维护、批量、需要审计 |

**便携版保留了什么**：范围契约、锚点引用、性质分层、反编造规则、提示注入防护——
这些是方法论内核，与实现无关。

**便携版放弃了什么**：机器门禁、发布链、增量重读、投影器。这些需要代码。

## 包里有什么

```
skills/funnelread/
  SKILL.md                       # 主指令（Agent 读这个）
  selfcheck.py                   # 自包含性自检（零依赖）
  references/
    methodology.md               # 四层漏斗、引用格式、性质判定
    methodology-adler.md         # 艾德勒 15 条规则对应（方法论依据）
    chapter-brief.md             # 单章简报结构
    chapter-brief-schema.json    # 简报 JSON schema
    output-schema.json           # 资产 schema（唯一真源）
    reading-contract.md          # 范围契约与章节处置（核心机制）
    multi-source.md              # 多文本共识与分歧
    structure-map.md             # 无标题长文的语义切章
    blind-review-protocol.md     # 隔离验证
    TROUBLESHOOTING.md           # 常见失败与排查
```

## 与完整版的同步

`references/output-schema.json` 必须与仓库根目录的同名文件**逐字节一致**
（`tests/test_v2_portable_skill.py` 会校验）。改 schema 后记得同步：

```bash
cp references/output-schema.json skills/funnelread/references/
python -m unittest tests.test_v2_portable_skill
```

版本号必须与 `pyproject.toml` 一致（同样有测试校验）。
