# Obsidian vault 投影（vault-3）

`obsidian/` 是 JSON 资产的**人类导航层**，不是第二个内容源。它把一本书拆成可链接的书、主题、论点、概念、行动与章节笔记；完整主张、全部 evidence、审计字段仍以 `single/*.json` 为准，章节正文以 `extracted/*/children.jsonl` 的提取层为准。人读方式见仓库根目录的 `READING-GUIDE.md`。

## 0.18 相对 vault-2 的变化

- **论点笔记三层化**：`要点` 常显；`完整主张`、`证据与出处` 改为默认折叠 callout；ID、哈希、全量锚点留在 frontmatter。证据从"只列前 2 条"改为全部列出并各自带锚点。
- **章节笔记瘦身**：只留一段导读与全部块 ID（折叠 callout），避免把整本书复制进 vault。块 ID 保持原样，`[[章节#^块ID]]` 仍可跳转。（此后的移动端修订改为整段保留原文，见下节。）
- **个人层**：`个人层/00 我的书架.md`、`01 我的批注.md`、`02 跨书 MOC.md` 由生成器补模板但从不覆盖；不进 manifest 计数、不做哈希门禁，只参与链接解析。
- **跨书概念对照**：`multi/M0C 跨书概念对照.md` 并列两书概念，不虚构概念合并；M01/M02 同名共识改用共识正文做区分标签。
- **投影层清洗**：OCR 页码标记 `[29]`、残缺引号、列表 repr 在投影时清理，JSON 审计真源不变。没有任何 `display.key_points` 时，从 `argument` 按句末标点整句拆分。

## 移动端版式修订（vault-3 内）

手机竖屏读 vault 的修订，schema 仍是 `vault-3`，块 ID 与门禁契约不变：

- **折叠真的盖住内容**：章节「原文块锚点」callout 里的空行写成 `>`。CommonMark 中不带 `>` 的空行会结束 blockquote，此前折叠只盖住标题两行、锚点列表常显（最长一篇 291 行）。
- **章节锚点整段保留**：块锚点正文不再截断到 140 字，`extracted/` 不在 vault 里也能核对完整原句；页码标记与残缺引号仍在投影层清洗。
- **锚点全部可点**：论点的「证据与出处」、概念/行动/多书关系的「来源锚点」统一走 `source_ref_link()`，解析到章节块就写 `[[章节#^块ID|引用]]`，解析不了才降级为行内代码。多书关系按 `source_id` 取该书的章节表，避免两书同章节号串台。行动笔记补了「来源锚点」一节。
- **面包屑与前后篇**：argument/theme/concept/action/chapter 正文顶部一行 `[[书]] › [[主题]]`（无主题时用类型名兜底）；论点笔记底部「同主题前后篇」给出上一篇/下一篇。
- **表格降列**：书索引「论点速查」由 4 列表格改成列表；`90 Dataview 索引` 的每个 TABLE 查询加 `LIMIT`（章节表 40 条），章节表去掉长数组列；个人层 `00 我的书架`、`02 跨书 MOC` 改成列表式模板（手机上编辑表格极难），仍然只补缺失、不覆盖已有内容。
- **去重复文字**：`- [[链接]] — 说明` 在说明与链接标题逐字相同时省略 ` — 说明`。
- **文件名按语义边界截**：`safe_stem()` 不再留下尾部 `…` 或半截标点，被截断的标题退回最后一个标点/引号边界。
- **章节 frontmatter 瘦身**：`source_refs` 全量数组（最长 126 项）改为 `source_ref_count` + `source_ref_first` / `source_ref_last`，全量锚点本来就在正文逐段列出；`paragraph_count` 保留。`check_vault.py` 不校验该字段，门禁不受影响。
- **要点不再出碎片**：`reading_view.key_points()` 只在句末标点切分，单句超宽也整句保留，只有超过两倍宽度（默认 144 字）才截断加省略号。真书 S001/S002 已补人工 `display.key_points`（38 条论点、128 条完整句要点），常显层不再出现分句碎片与证据里的 OCR 噪声句。
- **边界层标明反证**：`boundary_view()` 有 `counter_evidence` 时前缀「反证引文（原文另有相反或限定说法，核对后再用）：」，避免读者把反证原句当成论点自身的适用边界；JSON 里的证据与原文不动。
- **关键概念改列表**：report 的「关键概念」由 2 列表格改成 `- **术语**：定义`（窄屏下定义列要折 4–5 行）；门禁 `check_report_consistency.concept_count()` 同时接受表格行与列表项，两种版式计数一致。多书报告的「全景与文本清单」「分类聚类」两张 3 列表也改成列表，多书报告常显表格归零。

## 生成

```bash
python -m funnelread tool run vault --results-dir project/investing
python -m funnelread tool run check-vault --results-dir project/investing
```

默认输出到 `<results-dir>/obsidian/`。生成器读取：

- `single/*.json`：书、主题、论点、概念、行动、多书关系；
- `multi/*.json`：只生成共识/分歧关系笔记；
- `extracted/*/manifest.json` + `children.jsonl`：章节标题、段落与 canonical block ID；
- `reanalysis/best.json`：release 指针（存在时）。

生成器不改写 JSON，也不读 Markdown 报告。

## 目录

```text
obsidian/
  manifest.json
  00 <category> 总览.md
  90 Dataview 索引.md
  99 Graph 视图.md
  .obsidian/graph.json
  books/
    <source_id> <book title>/
      <source_id> <book title>.md
      themes/<source_id>-T01 <theme>.md
      arguments/<source_id>-A01 <short title>.md
      concepts/<source_id>-K01 <term>.md
      actions/<source_id>-ACT01 <action>.md
      chapters/<source_id>-C001 <chapter>.md
  multi/
    M00 <multi title>.md
    M01 <consensus label>.md
    M0C 跨书概念对照.md
    D01 <divergence topic>.md
  个人层/
    00 我的书架.md
    01 我的批注.md
    02 跨书 MOC.md
```

`个人层/` 是用户自有命名空间：`render_vault.py` 只在文件不存在时写模板，从不覆盖；`check_vault.py` 不检查它的哈希、覆盖与内容，只把它纳入 wikilink 解析，使生成笔记可以链到个人笔记。

- 章节笔记带 canonical block ID；论点/主题来源锚点优先链到对应章节块，解析不了才降级为 code ref。
- 多书层只生成共识/分歧关系笔记，不复制单书 `core_arguments` 的正文；单书论点只在 `books/` 下存在一份。
- 生成器保留未识别的用户笔记；重新生成不会删除它们，但会用同名文件覆盖自己生成的内容。

## Block ID 约定

提取层的 `source_refs` 形如 `S001#C003-P0001`。章节笔记把段落写在折叠 callout 里，整段不截断：

```text
> [!quote]- 原文块锚点（N 段 · 展开核对）
> 段落文字来自提取层，整段保留不截断……
>
> - `S001#C003-P0001` 段落正文 ^S001-C003-P0001
```

callout 内的空行必须写成 `>`：不带 `>` 的空行会按 CommonMark 结束引用块，折叠就只盖住标题。

论点来源锚点写成：

```text
[[S001-C003 序#^S001-C003-P0001|S001#C003-P0001]]
```

因此 `S001-C003-P0001` 是稳定块 ID，`S001#C003-P0001` 仍是 JSON 与审计使用的 canonical 引用。块 ID 不由人工编造；生成器从 `children.jsonl` 的 `source_refs` 派生。章节笔记里 `S001#C003-P0001` 以行内代码做段落标签（它是跳转目标本身），其余笔记里的锚点一律是可点链接。

## Frontmatter 约定

所有投影笔记使用 YAML frontmatter，核心字段：

| 类型 | 字段 |
|---|---|
| `book` | `source_id`、`asset_version`、`asset_sha256`、`schema_version`、`scope`、`reader_status`、论点/主题/章节/概念/行动数量，可选的 `release` / `release_sha256` |
| `theme` | `theme_id`、`book`（wikilink）、`argument_ids`、`asset_version`、`asset_sha256`；`chapter_ids` / `source_refs` 在正文末尾的 `funnelread:theme-meta` 隐藏注释里 |
| `argument` | `argument_id`、`book`、`theme`、`statement_type`、`confidence`、`evidence_count`、`source_refs`、`aliases`、`asset_version`、`asset_sha256` |
| `concept` | `concept_id`、`term`、`book`、`source_refs`、`asset_version`、`asset_sha256` |
| `action` | `action_id`、`step`、`book`、`prerequisites`、`source_refs`、`asset_version`、`asset_sha256` |
| `chapter` | `chapter_id`、`chapter_title`、`book`、`section_path`、`pages`、`source_ref_count`、`source_ref_first`、`source_ref_last`、`argument_ids`、`theme_ids`、`paragraph_count`、`chapter_source_sha256`、`asset_sha256` |
| `consensus` / `divergence` | `relation_id`、`category` / `classification`、`source_ids`、`confidence` / `source_ids`、`asset_sha256` |
| `dataview` / `graph_guide` | `category`、查询/图谱说明 |

`book` / `theme` 字段是 Obsidian wikilink；正文顶部还有一行 `[[书]] › [[主题]]` 面包屑。正文只展示一句话摘要、完整主张、代表证据与折叠的全部证据，来源锚点列在末尾，论点笔记再加同主题前后篇。章节笔记保留提取层的完整段落用于定位与核对；审计字段仍留 JSON。

## Dataview 与 Graph

- `90 Dataview 索引.md`：提供书籍、论点、主题、章节、行动、多书关系的可选查询；需要 Obsidian Dataview 插件（手机端要在「设置 → 第三方插件」里手动安装并启用），不影响纯 Obsidian 阅读。每个 TABLE 查询都带 `LIMIT`（章节 40 条、论点 60 条、其余 50 条），避免手机上一次渲染上百行；完整清单看书索引与主题页。
- `99 Graph 视图.md`：说明颜色分组与推荐布局。
- `.obsidian/graph.json`：生成器写入/合并 `colorGroups`（book/theme/argument/concept/action/chapter/consensus/divergence/category），不覆盖用户已有的其他 graph 参数；在 Obsidian 里调整视图参数不会被门禁当成 stale。

## Manifest 与门禁

`manifest.json` 绑定：

- `source_assets`：每本 single / multi 的路径、版本、SHA256；single 额外绑定 release 路径与 `release_sha256`（来自 `reanalysis/best.json`）。
- `source_chapters`：每本 `children.jsonl` 的路径、SHA256 与章节数；提取层变化会让 vault 过期。
- `graph`：`.obsidian/graph.json` 路径与应存在的颜色分组查询。
- `best`：当前 `best.json` 的路径、SHA256 与两本书的 release 指针。`best.json` 一旦变化，旧 vault 就过期。
- `note_counts` / `notes`：生成器写出的笔记清单；不含用户新增笔记。

`check_vault.py` 会检查：

1. manifest schema / generator / generator_version / category；
2. single/multi 资产哈希与 `children.jsonl` 哈希是否变化；
3. `best.json` 是否变化（release 指针是否仍匹配）；
4. 每个论点/主题/概念/行动/章节是否有笔记；
5. 所有 `[[wikilink]]` 是否解析到已生成的笔记名；
6. `[[note#^block]]` 的块 ID 是否真的存在于目标笔记；
7. 笔记名是否重复、数量是否与 manifest 一致；
8. 图谱配置与颜色分组是否存在；
9. 笔记 frontmatter 的 `asset_sha256` / `chapter_source_sha256` 是否仍是当前资产/提取层。

失败时输出 `quality/vault-check.json`。`manifest.json` 和 `vault-check.json` 都是审计产物，不应手改。

## 边界

- 章节笔记保留导读与折叠的完整段落块锚点；不要把 vault 当原文出版物，出版级原文仍在 `extracted/` 与来源文件。整段投影会让 vault 体积随书增长（当前两本书约 28 万字符）。
- 不生成 Dataview 之外的动态查询运行时；插件缺失时查询只显示代码块。
- 不进入 `finalize_release` 的 release 绑定；vault 通过 manifest 绑定 release，而不是成为 release 的一部分。
- 生成笔记不是手工编辑区：重新生成会覆盖。要写自己的笔记请用 `个人层/`，或用 `[[链接]]` 引用生成笔记。
- 多书 `consensus_lib` 的 `category` 可能重复（例如两组都叫“自我与资金纪律”）；0.18 起笔记名改用共识正文短标签区分，关系 ID `M01` / `M02` 仍按原始清单顺序分配，内容分类不改。
- `display.key_points` 是可选覆盖层：缺失时从 `argument` 按句末标点整句拆分，不新增主张，也不为凑条数切出半句碎片；拆分结果不是正式标题。
- 文件名改动会让旧笔记被 `prune_superseded_notes()` 清理：`safe_stem()` 修订后重投影，带 `…` 的旧文件名会消失，个人层里指向旧文件名的链接需要自己改。
