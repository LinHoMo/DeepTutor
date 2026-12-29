# 多格式图书阅读与预处理规范

> 核心包只做纯文本精读；本文件描述的 PDF/EPUB/OCR/视觉/断点续跑脚本只在完整仓库中提供。只安装 core zip 时不要按本文执行。

## 一、先解析，再分块，最后精读

将文件处理拆成三个独立阶段：

1. **解析**：从 PDF、EPUB、TXT 等格式取得按正确顺序排列的正文和结构。
2. **标准化与分块**：统一章节、段落、来源定位和元数据，生成父子块。
3. **漏斗精读**：顺序覆盖父块，按需使用子块定位证据，再进行全局综合。

不得把解析失败、OCR 缺失或空输出当作「这本书没有内容」。解析质量未通过时，先修复输入，不进入核心结论生产。

## 二、格式路由

| 输入 | 默认处理方式 | 关键检查 | 降级与升级 |
|---|---|---|---|
| PDF | 使用运行环境提供的成熟 PDF 阅读能力，先提取为文本/Markdown | 页数、正文量、乱码、页序、页眉页脚、图表 | 复杂版面使用结构化提取；重要图表和异常页渲染原页核对 |
| 扫描 PDF | PDF 阅读能力配合本机 PaddleOCR 或 Tesseract | 中文语言包、每页正文量、混合扫描页 | OCR 不可用时明确停止；不得把扫描页当空白页 |
| EPUB | `ebooklib + BeautifulSoup + html2text`，按 spine 顺序 | 目录残留、章节顺序、空章节、图片说明 | 解析异常时检查 XHTML；DRM 无法解析时如实说明 |
| TXT | BOM/编码检测后统一 UTF-8，重建章节与段落 | UTF-8、GB18030、Big5、乱码、硬换行 | 编码置信度不足时提示，不静默输出乱码 |
| Markdown/HTML | 保留标题层级和段落，移除脚本样式 | 标题层级、重复导航、正文覆盖 | 无标题时使用单章，不虚构章节 |
| DOCX 等 Office 文档 | 使用运行环境提供的 Office/文档解析能力 | 标题、表格、文本框和脚注 | 不用普通二进制读取代替文档解析 |
| MOBI/AZW3 | 优先使用已安装的 Calibre 转为 EPUB | 转换后章节与字符完整性 | 无成熟转换器时要求提供 EPUB/TXT/PDF，不自制私有格式解析器 |

PDF 的阅读、扫描检测和原页核对由运行环境中的 PDF 能力负责；优先复用成熟工具，不要自行拼装不稳定的 PDF 阅读链路。Skill 内的 `prepare_book.py` 负责 EPUB/TXT/Markdown/HTML，以及已提取 Markdown 的标准化和分块。

扫描 PDF 经 OCR 得到 Markdown 后，不要直接进入 `prepare_book.py`。先用 `funnelread/toolchain/ingest/clean_ocr_markdown.py` 做一次轻量后处理：

```bash
python -m funnelread tool run clean-ocr <ocr.md> <cleaned.md> \
  --known-headings <headings.txt> \
  --body-start-page 23
```

脚本只做保守清洗：删除重复页眉、纯页码、目录页残留；将目录标题和正文短标题提升为 Markdown 标题；保留 `<!-- Page N -->` 页码注释。它不重写正文、不猜测 OCR 缺失内容。真实扫描书中发现，若不做这一步，每页重复页眉会被误识别为大量空章节，部分标题会与正文粘连，导致章节定位失真。

人工提供的 `known-headings.txt` 必须用 `funnelread/toolchain/ingest/validate_headings.py` 做溯源：`matched` 表示标题出现在 OCR 原文，`manual_correction` 表示仅在忽略破折号变体后匹配，`unmatched` 的条目不得继续用于章节提升。目录、前言和版权页若因正文起点设置被排除，必须单独说明或另存资产，不得静默丢弃。

### 视觉交叉验证路径

原页视觉观察是与文本解析并列的独立证据通道，用于验证而非重复 OCR。完整流程、状态枚举、命令与硬约束见 `references/visual-review.md`，此处只保留摄取阶段的三条要求：

1. 扫描页出现 `Image omitted`、父块硬切或前置页排除时，先用 `funnelread/toolchain/ingest/build_visual_queue.py` 生成复核队列，不能凭文本层猜测原页内容。
2. 确认的 OCR 错字只能写入 `*.visual-corrected.md` 派生层；`content.raw.md` 与 `content.md` 永不覆盖，原始文本是引用校验基线。
3. 视觉状态为 `partial_confirmed` 时不得声称全书已完成视觉核对；空白页确认后把警告降级为无信息损失。

## 三、标准中间产物

每本书使用独立输出目录，至少生成：

- `manifest.json`：标题、来源编号、原始格式、提取器、状态、统计与警告。
- `content.md`：规范化正文，保留章节和稳定来源定位。
- `parents.jsonl`：约 4500 字符的结构父块，用于顺序阅读和综合。
- `children.jsonl`：约 1200 字符的子块，用于检索和证据定位。
- `quality.json`：空章节、替换字符、重复段落、正文覆盖等质量检查。

每块必须包含：`source_id`、`chunk_id`、`sequence`、`chapter_id`、`chapter_title`、`section_path`、`section_path_text`、`text`、`char_count`、`source_refs`、`pages`。

`section_path` 是"部 → 章 → 节"的标题链（数组，末项等于 `chapter_title`），`section_path_text` 是同一条链的 `" > "` 拼接版本，供人读报告与引用展示使用。只有 `chapter_id` 时，读者看到 `S002#C025-P0001` 无法判断这句话在第几部分、哪个小节下面；`section_path` 就是补这个层级。

- 标题级别来自 Markdown 的 `#` 个数；级跳（`##` 直接到 `####`）按最近的小级别祖先继承，不得断链。
- 块跨章时 `section_path` 取**起始章节**的链，因为块的阅读起点在那里。
- 已交付的书不必重建分块：`funnelread/toolchain/core/enrich_section_path.py` 只加字段、不动 `chunk_id` 与 `source_refs`，幂等可重跑；**默认 dry-run，确认 diff 后加 `--apply` 才写盘**（写前自动备份）。
- `funnelread/toolchain/core/inspect_chunks.py` 会统计 `missing_section_path`，有缺失即退出码 2，`run_checks.py` 判失败。

来源定位优先级：

1. PDF 实际文件页序，例如 `S002#p.18`。
2. EPUB 章节与段落，例如 `S001#C003-P0004`。
3. TXT/Markdown 重建章节与段落，并明确这是解析后定位，不伪装成原书页码。

## 四、父子阅读策略

### 父块：保证完整覆盖

- 按章、节、段落顺序读取全部父块。
- 每个父块生成中间萃取：候选主题、论点、论据、概念、方法、边界和引用。
- 跨块合并时保留所有关键来源，不因为去重而丢失限定条件。

### 子块：保证定位精度

- 用于查找特定术语、数据、案例和观点出处。
- 命中后回到所属父块或原章节核对上下文，不直接凭孤立子块下结论。

### 全局综合

- 只有完成全部父块覆盖后，才能把状态设为 `complete`。
- 未读章节、解析失败页和无法识别的图表必须进入 `missing_information`。
- 不因单章出现高频词，就把该章主题当作全书核心结论。

默认采用结构分块，不在没有评测证据时引入高成本语义分块或 Agentic 分块。字符预算只是当前中文图书的工程起点，不等于通用 token 标准；后续接入嵌入模型时，再按实际 tokenizer 校准。

## 五、质量门槛

### 阻断性问题

出现以下任一情况，不得标记 `complete`：

- 提取命令失败或输出文件不存在。
- 扫描页需要 OCR 但未执行 OCR。
- 大段乱码、替换字符或正文为空。
- EPUB spine 顺序未使用，导致章节顺序无法确认。
- 父块遗漏正文或来源编号无法回溯。
- 只读目录、样章或部分页面，却声称总结全书。
- 父块文本加载审计未覆盖全部父块。
- 引用没有通过 `funnelread/toolchain/core/verify_refs.py` 的存在性检查。
- 低相关证据条目未经人工核对就交付。

### 警告性问题

以下情况可继续部分精读，但必须披露：

- 页眉页脚或目录残留较多。
- 图片、表格、公式或脚注可能未完整提取。
- 重复段落比例异常。
- 章节过短、空章节或标题识别不稳定。
- 印刷页码与 PDF 文件页序不一致。
- 父块末尾缺句读标点，说明原段落可能被 OCR 截断或硬切，虽不阻断但必须计入 `chunk-inspection.json`。
- 人工目录标题未全部通过溯源。

文本加载审计只证明分块被读取并哈希，不证明模型理解了内容；交付报告不得把它表述为「理解覆盖」。

## 六、工具选型原则

- 优先复用运行环境和成熟开源组件，不为已有能力重写解析器。
- 原生数字文本不默认使用重型 OCR/VLM；扫描件和复杂版面再升级。
- 采用新解析器前检查代码与模型权重许可、硬件要求和版本稳定性。
- 不以厂商自测准确率替代真实书籍测试；以本书的章节覆盖、引用定位和结论核对结果为准。
- 原始书籍始终只读，所有中间产物写入独立成果目录。

## 七、生产摄取命令速查

以下命令只在输入为 PDF、扫描件或需要审计摄取链时使用；纯文本、Markdown、HTML、EPUB 直接走 `prepare_book.py`。

### PDF 文本层与扫描判定

```bash
python -m funnelread tool run extract-pdf <book.pdf> --output <dir>/content.raw.md \
  --report <dir>/extract.json --backend auto
```

- `text`：`pdftotext -layout` 取文本层，适合原生数字 PDF。
- `ocr`：`pdftoppm` + `tesseract`，需 `--tessdata-dir`；中文语言包缺失时明确失败。
- `docling`：版面模型，标题/表格/阅读序与页码；只在显式指定时启用。
- `vision`：模型逐页读图转录，脚本只登记 provenance，正文由模型/人工产出。
- `auto` 以“每页中位字符数 < 40”判扫描件，拒绝输出空文本层（退出码 2），不得把空白当正文。
- 首次用 docling 先设 `HF_ENDPOINT=https://hf-mirror.com`；权重缓存到 `~/.cache/huggingface/hub`。CPU 约 20 秒/页，258 页约 40 分钟；会截断日期、标题多空格、重复段落，`dedupe_adjacent_blocks` 已处理重复。

整书不要一把梭，用可续跑分段：

```bash
python -m funnelread tool run extract-pdf-resume <book.pdf> --workdir <parts-dir> \
  --output content.raw.md --report extract.json --backend docling --chunk-pages 20
# 先验证一小段
python -m funnelread tool run extract-pdf-resume <book.pdf> --workdir <parts-dir> \
  --output content.raw.md --report extract.json --pages 23-42 --max-chunks 1
```

按页段落盘为 `parts/p0023-0042.md`，重跑跳过已完成段，只补缺失段；拼接不改写正文，缺页写入 `missing_pages`。

### 清洗、页号与规则修正

```bash
python -m funnelread tool run clean-ocr <ocr.md> <cleaned.md> \
  --known-headings <headings.txt> --body-start-page 23
python -m funnelread tool run validate-headings --headings <headings.txt> --raw-markdown <content.raw.md>
python -m funnelread tool run reflow-text <in.md> <out.md>
python -m funnelread tool run strip-footer <in.md> <out.md>
python -m funnelread tool run restore-pages --reference <with-page-markers.md> <target.md>
python -m funnelread tool run apply-text-rules <in.md> <out.md> --rules <rules.json>
python -m funnelread tool run audit-ocr --results-dir <results-dir> \
  --output <results-dir>/quality/ocr-anomaly-candidates.json
```

不变量：

- 去折行只合并不拆段，段落数必须不变（脚本打印 `paragraphs: N -> N`），否则 `Sxxx#Cxxx-Pxxxx` 编号漂移、引用全部失效。
- `content.raw.md` 是审计基线，任何阶段不得改写；确认的修正写回清洗层 `content.structured.md` 并重新分块。
- 页标记只落在换页处，章节与段落继承“当前有效页”；`quality.json` 的 `chapters_without_pages` 必须为空。
- `page_attribution` 四档：`complete`、`partial`、`none`、`not_applicable`（EPUB/TXT 无页码）。`none` 会让结构门禁失败；正文层被重写导致页标记消失时，用 `restore_page_markers.py` 按段落对齐补回。
- 页脚页码只在“页尾三位数 + 与页号偏移吻合”时删除；年份、指数点位不算噪声。
- 同一字符系统性误读用规则 JSON 批量纠正；每条规则必须写 `expected` 命中数，数量不符直接失败、不写入。

### 前置层与视觉复核

```bash
python -m funnelread tool run split-frontmatter --raw content.raw.md --pages 1-22 \
  --rules frontmatter-rules.json
python -m funnelread tool run check-frontmatter --results-dir <results-dir>
python -m funnelread tool run visual-queue --results-dir <results-dir> \
  --output quality/visual-review-queue.json
# 从队列取页号后渲染原页；render_pages 接收逗号分隔的物理页号
python -m funnelread tool run render-pages --pdf <book.pdf> --pages 5,24,54 --output-dir pages/
python -m funnelread tool run visual-apply \
  --record quality/visual-review-record.json \
  --sources content.structured.md --output-dir pages/corrected \
  --report quality/visual-correction-report.json --in-place
python -m funnelread tool run visual-coverage --queue quality/visual-review-queue.json \
  --record quality/visual-review-record.json --total-pages 259 \
  --output quality/visual-coverage.json
```

- 前置层必须能由同一份 raw + 规则文件确定性重建，`check_frontmatter.py` 不一致即失败。
- 视觉观察不直接覆盖正文；确认修正必须 `--in-place` 写回清洗层，否则派生层不参与分块与引用，等于没进证据基座。
- 覆盖率必须报 `pages_reviewed / total_pages` 与 `state=partial|complete`；高优先级页仍 pending 时退出码 2。

### 来源登记

每次提取必须写 `--report`：backend、引擎与版本、DPI/语言、页数、字符统计、输入 SHA256。`prepare_book.py --extraction-report <json>` 并入 `manifest.json` 的 `extraction`；扫描件重建还要带 `--origin <原始 PDF/EPUB> --source-path sources/Sxxx-书名.pdf --source-pages N`，否则 `source_sha256` / `source_bytes` / `source_pages` 会丢失。

`funnelread/toolchain/ingest/compare_engines.py` 用页级人工真值算 CER 与数字召回；`funnelread/toolchain/ingest/record_provenance.py` 写 `provenance_version / backend / tool / page_scope / source_sha256`，缺字段列 `missing_fields` 并标 `reproducible: false`，不假装可复现。

## 八、真实回归要求

每次修改解析或分块逻辑后：

1. 运行全部自动化测试。
2. 重跑真实 EPUB 与真实扫描 PDF；文字型 PDF 目前使用 `tests/fixtures/text_pdf.tex` 生成的合成 PDF，不同编码 TXT 使用 GB18030 夹具。真实文字型出版物仍需按实际项目补充。
3. 抽查每本书开头、中部、结尾章节及异常页。
4. 检查父块正文覆盖和来源引用。
5. 重新校验输出 JSON，再更新分发包。
