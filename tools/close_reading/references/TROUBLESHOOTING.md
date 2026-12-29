# FunnelRead 已知失败模式与处置

本文件记录真实生产测试中踩过的坑。新增修复必须同时补充自动化检查或规范条款，避免只修单个样例。

## 解析与 OCR

| 失败 | 现象 | 处置 | 防线 |
|---|---|---|---|
| 扫描 PDF 需要 OCR | PDF 提取工具退出码提示缺 PaddleOCR/Tesseract | 安装 Tesseract 与 `chi_sim` 语言包，显式设置对应的可执行文件、语言与数据目录环境变量 | `ingestion.md` 路由表 |
| 中文语言包下载失败 | `curl (56) schannel` | 改用 jsDelivr 镜像并强制 HTTP/1.1 | 本表 |
| EPUB 无 NCX | `Can not find ncx file` | `epub.read_epub(..., options={"ignore_ncx": True})`；测试夹具补 `EpubNcx/EpubNav` | `test_prepare_book.py` |
| XML 解析警告 | `XMLParsedAsHTMLWarning` | `warnings.catch_warnings()` 过滤特定 message | 测试输出 clean |
| 编码标签漂移 | `utf_8` 被写成 `utf-8-sig` | `normalize_encoding_label` 统一，并在无 BOM 时把检测到的 sig 归一为 `utf-8` | `test_utf8_txt_chapters_and_encoding` |
| 页码未传播 | 父块 `pages` 为空 | 分块时继承 `chapter.pages`，遇页注释再追加 | `test_markdown_headings_and_page_notes` |
| 重复页眉被当标题 | 每页页眉进入正文，章节虚增 | `clean_ocr_markdown.py` 检测跨页重复短行并删除 | `test_removes_repeated_running_header` |
| 部分标题与正文粘连 | `第五部分...` 后被误判为一级标题 | 限制 `PART_RE` 长度不超过 50 且需完整匹配 | `test_part_header_with_embedded_body_is_not_promoted` |
| 人工目录表含猜测 | 部分标题在 OCR 原文中不存在 | `validate_headings.py` 输出 matched / manual_correction / unmatched；删除 unmatched | `heading-provenance.json` |

## 引用与证据

| 失败 | 现象 | 处置 | 防线 |
|---|---|---|---|
| 区间引用不存在 | `S001#C004-P0004-P0010` 无法在正文定位 | 契约支持区间语法，`verify_refs.py` 校验起止锚点；证据保留多锚点数组 | `validate_output.py`、`reference-integrity.json` |
| 只留起点丢失跨度 | 为通过存在性检查把区间改成起点 | 记录 `reference_policy`；证据项用 `source_refs` 数组保留真实跨度 | 本表 |
| 复合论断相关性低 | 11/28 条证据词面重叠过低 | `verify_evidence.py` 初筛 + 在原文中定位真实锚点补全，复筛 0 低分 | `evidence-relevance.json` |
| 立场与证据错配 | agent 提炼后未核对上下文 | 低分必须人工复核，不得只看引用是否存在 | `ingestion.md` 质量门槛 |
| 1.1 升 1.2 丢语义 | 自动补 `theme_tree` 只能编出空泛主题，反而掩盖未读 | 只接受 `--theme-map` 显式主题；没有主题就输出模板并退出 2，不自动编 | `test_migrate_asset_1_2.py` |
| `full` 名不副实 | 声称全书精读，章节处置里仍有 `not_read`/`inherited_unverified` | 改 `scope=thematic` 并写目标章节，或真的补读后再声明 `full`；不要改门禁放行 | `check_reading_contract.py`、`test_reading_contract.py` |
| 章节处置漏章 | 只写目标章节，`parents.jsonl` 里的空章/范围外章节没落状态 | 处置文件必须覆盖全部章节；空章标 `empty`，范围外标 `not_read`/`inherited_unverified` | `check_reading_contract.py` |
| `cited_by` 对不上 | `read_cited` 但引用的 `argument_id` 不存在 | 先改资产或处置；不要为了让门禁通过写假 ID | `check_reading_contract.py` |
| 源哈希漂移 | 处置文件与 `parents.jsonl` 不同源 | 重新计算并写 `source_manifest_sha256`；换书/重切章后必须重算 | `check_reading_contract.py` |
| 把引用覆盖当阅读覆盖 | `citation_coverage` 低就硬凑引用，或高就声称读完 | 引用只作密度诊断；阅读范围以章节处置为准，范围外未读要透明 | `reading-contract.md` |
| 无标题长文本切错 | 覆盖连续但把跨主题段落整段归入一章 | `structure-map` 只校验覆盖，不保证语义；先做段落归一化，再人工抽检边界 | `test_structure_map.py`、`project/_tooling/unheaded-pilot/report.md` |

## 多文本整合

| 失败 | 现象 | 处置 | 防线 |
|---|---|---|---|
| 伪共识 | 为凑两个来源把共享常识写成独立共识 | 新增 `independence` 枚举，共享常识显式标注 | `multi-source.md` |
| 自我否定分歧 | `agreement` 写「并不根本冲突」却仍在分歧表 | 新增 `classification=口径差异`，必须改列 | `multi-source.md` |
| 来源错配 | 把 A 的论据写到 B 名下 | 共识/分歧均要求 `source_ids` 与 `source_refs` 同来源 | `validate_output.py` |
| 派生漂移 | 单书资产改了，multi 选录论点还是旧文本/旧哈希 | 更新 `metadata.derived_from` 并同步 8 条副本；不要只改版本号 | `check_multi_binding.py` |

## 工程与交付

| 失败 | 现象 | 处置 | 防线 |
|---|---|---|---|
| 子任务限流 | 429 频率限制导致后台子代理失败 | 主进程接手，不等待重试 | 本表 |
| 路径替换失效 | Git Bash 把反斜杠路径转成 `C:/...`，替换未命中 | 用独立 Python 脚本文件而非 `python -c` 处理 Windows 路径 | 本表 |
| 包体过大 | Skill zip 含 9MB 书籍数据 | 分发包只含 Skill 逻辑，结果数据留在成果目录 | 打包步骤 |
| 阅读无审计 | 声称读完但无证据 | `audit_reading.py` 记录逐块文本加载与哈希 | `reading-coverage-audit.json` |
| 渲染清单丢失 | 分批调用 `render_pages.py` 时后一批覆盖前一批清单 | 按页码合并既有清单后再写盘 | `render-manifest.json` |
| 视觉修正误判 | 凭印象把目录「大蓝等级」改成「大蓝筹等级」，放大复核后确认 OCR 原本正确 | 二次高分辨率裁剪复核后才写入记录；不确定的不改 | `visual-review-record.json` |
| 评估器假满分 | 绝对 `--results-dir` 下资产路径与报告里的相对路径不匹配，显示「0 refs」却给满分 | 路径统一归一化并加回归测试 | `evaluate_assets.py` |
| 修正覆盖原文 | 视觉修正若直接写回正文会破坏审计基线 | 只生成 `*.visual-corrected.md` 派生层，原 OCR 保留 | `apply_visual_corrections.py` |
