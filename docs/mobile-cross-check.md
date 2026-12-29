# 手机 / 桌面布局交叉检查报告（DeepTutor 1.7.7 个人版）

检查日期：2026-12-28
检查范围：`tools/` 下学习记录前端 `study_records.js`、`study_subjects.js`、`study_records.css`（随 JS 注入）、`ui_mobile.css`、`ui_desktop.css`；对照运行中的本地服务 `http://127.0.0.1:3782` 做只读核对。
不在本次范围：StudyAI、Magpie、Yi；`TASKS.md`、`BUGS.md`、`docs/local-deployment.md`；桌面 GUI 操作；任何密钥或运行数据。

## 1. 运行环境与解释器

| 用途 | 解释器 | 说明 |
|---|---|---|
| API 契约 / 隔离测试（fastapi、httpx、deeptutor） | `.venv\Scripts\python.exe`（Python 3.12.14） | 隔离临时目录，不写本机数据 |
| CSS 静态解析（tinycss2、cssselect2） | `C:\Python314\python.exe`（Python 3.14） | `.venv` 未装 tinycss2/cssselect2 |
| vm React 渲染（Node 内置 `vm`） | 系统 Node v22.23.2 | 无外部 npm 依赖 |

所有检查均为只读：未写运行数据、未重启后端、未改动知识库/教材文件。

## 2. 现有检查覆盖与基线结果

交接材料位于 `C:\Users\31103\.codex\visualizations\2026\12\27\01a2b818-592e-7183-97b1-c06900105257\`。

| 脚本 | 验证对象 | 本次结果 |
|---|---|---|
| `integration-check.py`（`render()` / `RENDER`） | vm 内渲染学习记录/分类组件，覆盖 320×568、390×844、520×800、912×768、1280×800 五种宽度，主面板 / 侧栏两态；校验筛选菜单开关、搜索与分类计数、分组折叠、批量移动对话框、键盘与滚动、桌面面板内联定位 | 10 个快照（5 宽度 × 2 态）全部通过；记录 1 条已知软问题 `spaces-hide-all`（见遗留项） |
| `ui_desktop_check.py` | 离线静态选择器核对：解析 30 个构建 chunk、4175 个 JSX 候选，对照桌面 CSS 选择器覆盖率 | 64 条规则、184 个选择器条目、178 个去重选择器、208 个结构用例，**0 处未命中** |
| `overview-check.py` | `/api/dashboard/study-overview` 接口语义：作用域、本地午夜、空态、重测、进度/前三、权限、失败分支、响应字段（隔离 TestClient） | PASS：scopes, local midnight, empty, retest, progress/top 3, permissions, failures, response fields |
| `categories-check.py` | `/api/dashboard/study-categories` 契约：UTF-8 边界、并发乐观锁、作用域、损坏文件、硬链接拒绝（隔离多进程） | 40 条非法 PUT 被拒；8 线程 1×200 + 7×409；2 进程 1×200 + 1×409；3 个用户 / 2 个已注册工作区；7 类损坏文件；临时目录已清理 |
| `study-ui-check.py` | 把本地 3782 代理到隔离 FastAPI 端口，供人工浏览器目测；**不含断言**，本次未常驻运行 | —（人工目测入口，非自动化检查） |
| `study_overview.py` | study-overview 路由源码（被 `overview-check.py` 加载） | 随 `overview-check.py` 通过 |

## 3. 本次新增交叉检查

新增自建检查脚本：`tools/mobile_cross_check.py`（只读）。三部分：

- **A. vm 渲染边界**：复用 `integration-check.py` 的 Node `vm` 渲染方式，对五种宽度 × 主/侧两态逐快照断言筛选面板内联定位不越界：
  - 手机（<768px）：`left=8px`、`width=calc(100vw - 16px)`、`maxHeight ≤ 视口高度`、`bottom ≥ 8px`；
  - 桌面（≥768px）：`left + width ≤ 视口宽度 − 10`、菜单宽度 ≥ 344px。
- **B. CSS 静态审计**：tinycss2 解析 `study_records.css`、`ui_mobile.css`、`ui_desktop.css` 及注入 `study_subjects.js` 的 CSS 串；核对必备选择器、滚动/高度约束、对话框宽度与高度上限、长标题截断规则、窄屏媒体块完整性，并标记孤立 `@container` 块与窄屏固定大宽度。
- **C. 本地服务只读探测**：`GET /`、`/learning?study=records`、`/learning/books`、`/api/dashboard/study-categories`、`/api/dashboard/study-overview?timezone=Asia/Shanghai`。

### 3.1 结果数字

- CSS 规则解析：350 条；其中 `study_records.css` 内含 2 个 `@container` 块（见遗留项 2）。
- vm 快照：10 个，边界断言全部通过（无越界）。
- 本地服务探测：5 个端点均 **HTTP 200**。
- 阻塞问题：**0**。
- 已知软问题（非阻塞）：`spaces-hide-all`。

各快照面板内联定位（取自 vm 渲染）：

| 宽度 | 高度 | 侧栏态 | 面板定位 |
|---|---|---|---|
| 320 | 568 | 主 / 侧 | `left:8px`，`width:calc(100vw - 16px)`，`bottom:8px`，`maxHeight:544px` |
| 390 | 844 | 主 / 侧 | `left:8px`，`width:calc(100vw - 16px)`，`bottom:8px`，`maxHeight:640px` |
| 520 | 800 | 主 / 侧 | `left:8px`，`width:calc(100vw - 16px)`，`bottom:8px`，`maxHeight:640px` |
| 912 | 768 | 主 | `width:344px`，`left:558px`，`top:166px`，`maxHeight:570px`（右缘 902 ≤ 902） |
| 912 | 768 | 侧 | `width:344px`，`left:10px`，`bottom:103px`，`maxHeight:570px` |
| 1280 | 800 | 主 | `width:344px`，`left:926px`，`top:166px`，`maxHeight:570px`（右缘 1270 ≤ 1270） |
| 1280 | 800 | 侧 | `width:344px`，`left:10px`，`bottom:103px`，`maxHeight:570px` |

### 3.2 逐项核对结论

| 检查项 | 结论 |
|---|---|
| 筛选菜单（`dt-filter-*`）定位不越界 | 通过。手机为贴底全宽浮层；桌面右缘/上翻均在视口内，宽度下限 344px。 |
| 搜索与分类筛选 | 通过。菜单内分类搜索收窄选项；主面板标题搜索、分类/类型选择、计数与既有基线断言一致。 |
| 长标题截断 | 通过。触发按钮标题 `…ellipsis`；`.dt-shelf-name` 具备最小宽度与换行约束；移动端 `overflow-wrap:anywhere`。 |
| 批量移动对话框（`dt-catalog-editor`） | 通过。`width:min(500px,94vw)`、`max-height:88dvh`、`overflow:auto`；待移动清单 `max-height:38dvh`、`overflow:auto`；勾选/全选/标题筛选行为随基线通过。 |
| 书架分组折叠 / 展开 | 通过。分组头 `aria-expanded` 随点击切换；“全部收起 / 全部展开”计数正确，按分类 / 类型 / 时间三种分组均通过。 |
| 弹层与侧栏窄屏高度 / 滚动约束 | 通过。侧栏列表由原生 `flex:1;min-height:0;overflow-y:auto` 滚动；筛选选项、对话框、待移动清单各自具备滚动与 overscroll 约束。 |
| 线上与源码一致性（只读 GET + chunk 标记核对） | 一致。部署 chunk 内含 `min(500px,94vw)`、`max-height:88dvh`、`38dvh`、`calc(100vw - 16px)`、`dt-filter-options`、`dt-catalog-pick`、“已选 ”、“移动学习记录” 等当前源码标记；5 个端点 200。 |

## 4. 发现与修复

**本次未发现需要修复的阻塞级布局缺陷**，因此未修改 `study_records.js`、`study_subjects.js`、`ui_mobile.css`、`ui_desktop.css`。
- 未运行任何 apply / 同步脚本向运行目录写入文件；未重启后端；未改动运行数据。
- 既有桌面端与手机端断言在本次复核后仍全部通过（见第 2、3 节数字）。
- 新增可复跑检查：`tools/mobile_cross_check.py`。

## 5. 遗留项（非阻塞，建议后续在真实浏览器确认）

1. **`spaces-hide-all`（已知软问题）**：筛选菜单分类搜索框只含空格时，“全部”选项被隐藏。属边界交互，非布局越界；基线检查一直记为提示项，本次未改动。
2. **`@container` 祖先容器待浏览器确认**：`study_records.css` 内含 2 个未命名 `@container` 块（`max-width:740px`、`max-width:480px`），用于工具栏 / 条目在窄容器内的降级栅格；注入 CSS 内未声明 `container-type`，其生效依赖原生仪表盘祖先是否提供 inline-size 容器上下文。当前 vm 与 CSS 审计未发现越界，但无头环境无法实测容器查询是否命中；建议在 768–912px 区间真机/浏览器目视确认工具栏栅格是否按预期降级。
3. **范围外组件**：`study_home.css`、`knowledge_center.js`、`study_math.js`、`study_english.js` 及其 `@container` 规则不在本次学习记录交叉检查范围内；其样式随对应模块既有检查覆盖。

## 6. 复现命令

```powershell
# 桌面静态选择器核对（Python 3.14，tinycss2/cssselect2 + Node 内置 acorn）
cd C:\Users\31103\Desktop\DeepTutor
C:\Python314\python.exe -B -X utf8 C:\Users\31103\.codex\visualizations\2026\12\27\01a2b818-592e-7183-97b1-c06900105257\ui_desktop_check.py

# 学习记录 / 分类接口隔离测试（.venv）
.venv\Scripts\python.exe -B -X utf8 C:\Users\31103\.codex\visualizations\2026\12\27\01a2b818-592e-7183-97b1-c06900105257\overview-check.py
.venv\Scripts\python.exe -B -X utf8 C:\Users\31103\.codex\visualizations\2026\12\27\01a2b818-592e-7183-97b1-c06900105257\categories-check.py

# 本次新增的手机/桌面交叉检查（只读；退出码 0 = 无阻塞问题）
C:\Python314\python.exe -B -X utf8 tools\mobile_cross_check.py
```
