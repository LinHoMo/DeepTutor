# 示例：S003《史记·货殖列传》完整精读

> 这是 FunnelRead 端到端产出的**真实结果**（非手工编排的样例）：
> 一篇西汉古文，从原文到可审计的知识资产，再到两种投影。
> 全部文件可独立打开，无需安装本项目。

## 文件清单

| 文件 | 是什么 | 怎么看 |
|---|---|---|
| [source.txt](source.txt) | 原文（《货殖列传》全文，西汉司马迁，公版） | 阅读的起点，18K 字符 |
| [asset.json](asset.json) | **知识真源**：11 条论点、19 条证据、43 个锚点、6 章全覆盖 | 一切的源头；投影由它生成 |
| [report.md](report.md) | report-v1 通读报告（frontmatter 绑定资产哈希） | 桌面阅读 |
| [report.html](report.html) | 单文件 HTML（零外部依赖，手机可读） | 分享用；浏览器直接打开 |

## 这份精读做了什么

- **6/6 章**全部有阅读处置（`full` 契约），无跳章；
- **11 条论点**全部是跨句综合（7 条原文主张 + 4 条综合归纳，后者带 `basis_refs`）；
- 每条证据回指原文锚点（`S003#C00x-Pxxxx`），锚点在提取层逐字存在；
- 局限层诚实标注了「信息缺失」（如计然策七只列其五）与「局限」；
- 门禁（standard）通过——但**门禁通过 ≠ 语义正确**，语义判断留给读者。

## 复现路径

```bash
# 1. 建项目 + 摄取原文
python -m funnelread init ./my-classics --title "古籍精读"
python -m funnelread ingest ./my-classics examples/s003-huozhlie/source.txt --source-id S003

# 2. 阅读（真实精读：注入你的 runner；或先看确定性基线）
python -m funnelread run ./my-classics --source-id S003

# 3. 投影
python -m funnelread project ./my-classics --source-id S003 --only report html

# 4. 验证
python -m funnelread gate ./my-classics --source-id S003 --profile standard
python -m funnelread audit-evidence ./my-classics --source-id S003
python -m funnelread status ./my-classics --detailed
```

第 2 步若用默认确定性读取器，产出会与 `asset.json` **不同**（那只是抽取基线，
不是精读——对比见 `tests/evaluation_cases.md` 第四节三书基线表）。

## 版权说明

- `source.txt`：司马迁《史记·货殖列传》，西汉作品，公有领域；
- `asset.json` / 两份报告：本项目产出，分析文字为原创，引文为公版原文。
