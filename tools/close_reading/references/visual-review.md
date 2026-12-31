# 视觉交叉验证路径

> 核心包只做纯文本精读；本文件描述的 `render_pages.py` / `build_visual_queue.py` / 视觉复核记录只在完整仓库中提供。

模型识图不是"把 PDF 再 OCR 一遍"，而是与文本解析并列的**第二条独立证据通道**：用原页视觉观察验证文本层的结论，在清晰可辨且与上下文一致时提出修正，反过来提高图书理解质量。

所有路径均相对 `<results_dir>`；Skill 核心目录不保存任何原页图像或观察记录。

## 何时启用

- 扫描页 OCR 报告 `Image omitted`，但不确定是空白页还是丢失图表。
- 关键数字、表格结构、类别归属只存在于版面中，文字层被展平或错位。
- 证据相关性初筛低分、论点引用可疑，需要回原页核对。
- 前置页、目录页被正文起点排除，但需要确认层级与页码。
- 正文其余页未逐页观察时，必须把视觉状态标为 `partial_confirmed`，不得写成"全书已视觉核对"。

## 标准流程

1. 生成队列：

   ```bash
   python -m funnelread tool run visual-queue --results-dir <results_dir> --output <results_dir>/quality/visual-review-queue.json
   ```

   队列来自三类异常：原页 OCR 标记 `Image omitted`、父块硬切、前置页被排除。可用 `--source-id` 限定来源，`--front-matter-pages` 显式给出前置页。

2. 渲染原页：

   ```bash
   python -m funnelread tool run render-pages --pdf <原书.pdf> --pages 24,54 --output-dir <results_dir>/extracted/<source-dir>/visual-pages --prefix s002 --dpi 160
   ```

   页码使用 PDF 物理页序。`render-manifest.json` 跨批次累积，不会丢失先前渲染记录。

3. 逐页观察并记录到 `quality/visual-review-record.json`。每条观察包含：`page`、`printed_page`、`status`、`text_layer`、`visual_observation`、`ocr_corrections`、`impact`、`source_refs`。

   `status` 取值：`confirmed`、`confirmed_with_correction`、`confirmed_with_structural_correction`、`confirmed_with_structure_note`、`blank_page`、`unresolved`。无法辨认时只能标 `unresolved`，不得猜测。

4. 对确认的错字生成派生修正层：

   ```bash
   python -m funnelread tool run visual-apply \
     --record <results_dir>/quality/visual-review-record.json \
     --sources <results_dir>/extracted/<source-dir>/content.md <results_dir>/extracted/<source-dir>/content.frontmatter.md \
     --output-dir <results_dir>/extracted/<source-dir> \
     --report <results_dir>/quality/visual-correction-report.json
   ```

   脚本以空白容忍匹配处理 OCR 换行，逐条记录命中次数。结构类观察标记 `applies_to_text: false`，不参与替换。

## 硬约束

- 视觉观察不直接覆盖 `content.raw.md` 或 `content.md`；只写 `*.visual-corrected.md` 派生层，原始文本作为审计基线永久保留。
- 只有原页清晰可辨、且与上下文一致时才提出修正。存疑时先做高分辨率裁剪复核；仍不确定就不改。
- 空白页确认后，把"图片未导出"警告降级为无信息损失，不进入正文。
- 实质图表确认后，相关论点不得只以文字层结论为准，必须增加页码锚点或结构说明。
- 引用校验仍以原始文本加所有 `content.*.md` 的锚点并集为准；派生层只用于阅读与证据定位。
- `metadata.visual_review` 必须如实报告 `pages_reviewed` 与 `status`（`partial_confirmed` 或 `confirmed`）。

## 真实案例教训

- 目录条目"中国股市大蓝等级重心上行是有基础的"曾被怀疑错字"大蓝筹等级"，高分辨率裁剪复核后确认 OCR 原本正确，未写入修正。
- 8 个"图片未导出"页经视觉复核均为空白页，相关警告降级为零信息损失。
- 第 33 页表格结构确认后，财富转移论点新增 `S002#p.33` 锚点，并修正类别归属。

失败模式与防线同步记录在 `references/TROUBLESHOOTING.md`。
