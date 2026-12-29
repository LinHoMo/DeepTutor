# 摄取基准（ground truth 位置说明）

真实页面文本与渲染图**不放进 Git**（私有仓库也不复制整页原文），统一落在工作区：

```
project/investing/quality/ingestion-benchmark/
├── S002-p005.txt / S002-p006.txt / S002-p020.txt   # 助手逐段转录的真值
├── docling-p5.md / p6 / p20                        # docling 候选
├── rendered/                                        # 200dpi 原页 PNG
└── engine-benchmark.json                            # CER / 数字召回 / 决策
```

## 真值口径

- p5–p8、p20 由助手按 200dpi 原页逐段转录，页眉、页脚页码与插图不计入。
- 只覆盖 5 页（4 页正文/序 + 1 页目录），**不是**全书画质证明。
- 真值自身仍可能有残留错字；CER 是相对真值的偏差，不是绝对正确率。

## 当前结果（2026-11-22，5 页）

| 引擎 | 平均 CER | 数字召回 | p5 | p6 | p7 | p8 | p20（目录） |
|---|---|---|---|---|---|---|---|
| docling | 13.22% | 87.7% | 0.20% | 9.56% | 0.27% | 0.42% | 74.81% |
| vision（矫正前 raw） | 7.73% | 99.4% | 3.62% | 2.19% | 1.37% | 5.07% | 37.66% |
| vision（矫正后 frontmatter） | 6.81% | 99.4% | 3.22% | 1.91% | 0.68% | 1.48% | 37.66% |

读法：docling 在干净正文页（p5/p7/p8）已经不输 vision，p6 因阅读序错位落后；
决定性的差距在目录页（docling 长度比 0.252，只剩 5 条）。结论与决策见
`.../engine-benchmark.json` 的 `decision` 字段。

## 复现

```powershell
$env:HF_ENDPOINT="https://hf-mirror.com"
python funnelread/toolchain/render_pages.py --pdf project/investing/sources/S002-李大霄投资战略-第三版.pdf `
    --pages 5,6,7,8,20 --output-dir project/investing/quality/ingestion-benchmark/rendered --dpi 200
python funnelread/toolchain/extract_pdf.py <pdf> --pages 7 --backend docling `
    --output project/investing/quality/ingestion-benchmark/docling-p7.md `
    --report project/investing/quality/ingestion-benchmark/docling-p7.json
python funnelread/toolchain/compare_engines.py --golden-dir project/investing/quality/ingestion-benchmark `
    --candidate "docling=.../docling-p{page}.md" --candidate "vision_raw=.../content.raw.md" `
    --candidate "vision_corrected=.../content.frontmatter.md" --output .../engine-benchmark.json
```

真值 sha256 前缀：p5 `5002a20a208cb373`、p6 `523da7e809342b48`、p20 `e449e6e5c397861f`（各 16 位）。
