# AShare_Leader_Cycle

A 股短线龙头战法盘后复盘系统，聚焦 **大盘情绪温度五档 + 细分题材生命周期 + 精准主线识别 + 连板天梯联动 + 多周期 K 线与分时复盘拆解**，采用分级数据底座与两阶段按需采集，并提供前后端分离、支持 HTTP 与离线 `file://` 双模式的四板块复盘终端。

## 核心设计

### 1. 两层解耦的情绪体系
将“大盘全局水温”与“题材波段生命周期”彻底解耦，避免同名概念错位冲突：
- **大盘情绪温度（五档）**：`冰点 (<20)` / `低迷 (20~45)` / `活跃 (45~70)` / `火热 (70~88)` / `高潮 (>=88)`
  - 打分采用 `tanh` 软饱和跌停惩罚与低分指数平滑映射，杜绝极端下跌日堆积在 `0.0` 分；同时保留极端跌停安全阀（`dt >= 35` 且昨涨停溢价 `< 0` 强压至 `冰点`；`dt >= 20` 封顶为 `低迷`）。
  - 前端以**最绿 → 黄绿 → 金黄 → 橙 → 最红**连续渐变色阶统一呈现在顶部徽章、日历格、`1.1` 结论卡片、`1.3` 温度大字与近 30 日温度曲线（含 SVG 纵向渐变与分档圆点）。
  - 诊断文案直接刻画冷暖水位与单日升降方向（急杀 / 高位降温回落 / 由冰点大幅修复 / 大幅升温等）。
- **细分题材生命周期（五阶段 + 观察期）**：`启动期 / 发酵期 / 高潮期 / 分化期 / 退潮期`（+ `观察期`），独立刻画题材梯队演变与龙头接力。

### 2. 前端四大复盘板块（`web/`）
1. **一、大盘总览**（`overview.js`）：`1.1` 情绪结论与诊断（总仓/单票建议 + 语义高亮分点）、`1.2` 指数结构（近 30 日两市成交额与均量对照、7 大指数迷你 K 线与多周期悬浮卡）、`1.3` 市场情绪与连板高度（涨跌停区间分布、温度渐变走势图、近 30 日涨跌停生态与连板空间图）。
2. **二、主线题材识别与炒作结构**（`themes.js`）：`2.1` 主线簇概览（8 大主题簇）、`2.2` 细分题材炒作排行（含 `重点关注` 与手动 `★ 关注` 标签、10 日节奏条、前排代表点击直达 7 周期 K 线）、`2.3` 旧主线跟踪与潜力题材挖掘。
3. **三、连板天梯图**（`ladder.js`）：与第二部分细分题材严格对齐；提供同题材梯队高亮（右上角同步显示 `重点关注` / `老主线` 角标）、首板视图切换（全部 / 10:00 前 / 收起）与个股多周期 K 线悬浮卡。
4. **四、题材个股角色拆解和分时复盘**（`linkage_panel.js` + `roles_modal.js`）：炒作阶段 / 炒作题材（右上角同步显示 `重点关注` / `老主线` 角标）/ 个股角色三级级联筛选、星标关注过滤、收盘封板资金排序、题材内多股分时叠加与上涨顺序时间轴、1 分钟缩略分时及 7 周期交互放大弹窗。

> **`重点关注` 自动角标规则**（[app.js](web/assets/js/app.js) 中 `computeFocusMetaMap`）：针对非 `退潮期` / 非 `观察期` 细分题材，若同时具备 `连板总龙头`、`趋势中军`、`日内先锋` 三类核心角色，且涨停 `>= 8` 家、涨停密度 `>= 5.0%`，按综合强度取当日**前 2 名**，统一在第二、三、四部分联动展示红色 `重点关注` 标识。

### 3. 辅助交互工具（`web/`）
- **交易日历选择器**：每个可选日期下方竖排展示大盘温度档位（`冰点 / 低迷 / 活跃 / 火热 / 高潮`）与温度分，并按绿→红渐变色着色。
- **右侧悬浮工具栏**：快捷前/后一日切换（保持当前章节位置）、内嵌计算器（`calculator.js`：常规四则运算 / 持仓盈亏含佣金印花过户与免五 / 补仓均价）、外观切换（跟随系统 / 浅色 / 深色）、回到顶部。

## 项目结构

```text
AShare_Leader_Cycle/
├── .env.example                        # 环境变量示例
├── requirements.txt                    # Python 依赖清单
├── config/                             # 规则、词典与调度配置
│   ├── collector.yaml                  # 采集参数、维表 TTL、白名单、目标池规则与 7 大指数（含 ths883418 微盘股）
│   ├── theme_taxonomy.yaml             # 题材噪音过滤、泛概念表、别名映射、科技亲和校验与同源热词关联
│   ├── theme_overrides.yaml            # 人工维护的核心主线个股映射与排除名单
│   ├── cycle_rules.yaml                # 大盘五档温度阈值、position_matrix、题材五阶段参数与 8 大主线簇定义
│   ├── leader_rules.yaml               # 核心角色定位与退潮大面预警参数
│   └── schedule.yaml                   # 工作日 16:00 盘后自动化调度配置（--strict-today，唤醒补跑）
│
├── data/                               # 分层数据底座（Git 忽略，仅保留 .gitkeep）
│   ├── reference/                      # 静态参考维表与 K 线缓存
│   │   ├── trade_calendar.parquet      # A 股交易日历
│   │   ├── stock_taxonomy.parquet      # 个股申万 1/2/3 级行业、精准概念与东财市场热词
│   │   ├── concept_meta.parquet        # 同花顺概念成分股家数字典
│   │   ├── indices_kline.parquet       # 核心指数多周期 K 线（5m/15m/60m/daily）
│   │   └── kline_cache/                # 单股多周期 K 线按需缓存（tf_<code>.json）
│   └── daily/                          # 每日动态事实表（按交易日增量写入）
│       ├── daily_market_stats.parquet  # 每日全市场情绪指标时间序列
│       ├── boards/YYYY-MM-DD/          # 每日涨跌停/炸板/昨涨停池 + 核心指数日线
│       ├── themes/YYYY-MM-DD/          # 每日细分概念热度、申万行业热度、龙虎榜
│       ├── intraday/YYYY-MM-DD/        # 分时清单 + all_stocks_1m.parquet + all_indices_1m.parquet
│       └── raw_cache/                  # 临时全市场快照缓存
│
├── engine/                             # 龙头战法核心复盘引擎
│   ├── paths.py                        # 统一项目路径与 YAML 配置加载
│   ├── collectors/                     # 两阶段采集、题材清洗与 K 线模块
│   │   ├── calendar.py                 # 交易日历获取与交易日判定
│   │   ├── taxonomy_rules.py           # 读取 theme_taxonomy.yaml 规则与相关性权重计算
│   │   ├── concept_fetcher.py          # F10 概念、东财热词与同花顺元数据抓取/缓存
│   │   ├── taxonomy.py                 # 细分概念与申万三级行业聚合（门面重导出规则与抓取）
│   │   ├── market_indices.py           # 核心指数日线四级兜底与多周期指数 K 线包更新
│   │   ├── ths_micro.py                # 同花顺微盘股指数（ths883418）日线/分时抓取与昨收辅助
│   │   ├── market_stats.py             # 热点行业、阶段二分时清单与每日情绪序列更新
│   │   ├── stock_klines.py             # 个股多周期 K 线抓取缓存及单份 stock_klines.js 输出
│   │   ├── stage1_daily.py             # 阶段一盘后日级生态与指数多周期 K 线主控
│   │   ├── stage2_intraday.py          # 阶段二局部按需 1 分钟分时采集与合并
│   │   └── utils.py                    # 网络连通性检查、重试封装、代码标准化与数据落盘
│   ├── theme_radar.py                  # 主线雷达（8 大主线簇 + 精准细分题材 + 老主线退潮 + 潜力新题材）
│   ├── sentiment_cycle.py              # 大盘五档温度打分/判定 + 单一主线五阶段生命周期引擎
│   ├── leader_selector.py              # 核心角色拆解（空间龙头/趋势中军/日内先锋/补涨/梯队/退潮预警）
│   ├── intraday_analyzer.py            # 1 分钟分时复盘画像（VWAP占比/触板回撤/早盘3分/大盘共振）
│   ├── position_advisor.py             # 大盘五档温度 + 主线阶段 + 核心大面预警 → 仓位上限与风控修正
│   └── reporting/                      # 复盘报告生成子包
│       ├── ladder_builder.py           # 全市场连板天梯图构建（与第二部分题材及人工名单严格对齐）
│       ├── payload_builder.py          # 看板紧凑 JSON/JS 数据载荷（含 30 日情绪/指数序列）与 manifest 更新
│       ├── markdown_writer.py          # 一～四部分盘后复盘 Markdown 与区间回放报告渲染
│       └── pipeline.py                 # 每日复盘主控流水线（含连续 3 日退潮剔除与 UI 标的 K 线补齐）
│
├── web/                                # 独立前端复盘看板（支持 HTTP 与 file:// 双模式）
│   ├── index.html                      # 单页复盘看板入口（日期切换、悬浮工具栏、目录导航）
│   ├── assets/css/
│   │   ├── base.css                    # 暗/亮主题变量、五档温度渐变色阶、全局布局、徽章与 KPI 卡片样式
│   │   └── sections.css                # 主线卡片、天梯图、联动叠加图、角标、悬浮卡与弹窗样式
│   ├── assets/js/
│   │   ├── core.js                     # 共享状态、DOM 引用、温度/阶段样式映射与双模式/按需 K 线加载
│   │   ├── charts_base.js              # 通用 SVG 折线/K 线面板、悬浮卡定位与十字线交互
│   │   ├── sections/overview.js        # 一、大盘总览、30 日渐变温度走势与指数多周期悬浮卡
│   │   ├── sections/themes.js          # 二、主线簇概览、细分题材炒作（含重点关注标签）、旧主线与潜力题材
│   │   ├── sections/ladder.js          # 三、连板天梯图（含重点关注/老主线角标）、首板切换与 K 线悬浮卡
│   │   ├── sections/linkage_panel.js   # 四、题材内多股分时联动叠加图与上涨顺序时间轴
│   │   ├── sections/roles_modal.js     # 四、三级级联筛选（含重点关注/老主线角标）、角色表与 7 周期弹窗
│   │   ├── calculator.js               # 右侧悬浮计算器（常规 / 持仓盈亏 / 补仓均价）
│   │   └── app.js                      # 主协调器、focusMetaMap 计算、日历/主题控制与生命周期引导
│   └── server.py                       # 多线程本地 HTTP 服务（提供 /api/stock_kline 按需读取 kline_cache）
│
├── jobs/                               # 命令行与自动化任务入口
│   ├── post_market_job.py              # 盘后主任务（联网校验 → 阶段1采集 → 阶段2分时 → 阶段3复盘）
│   ├── backfill_job.py                 # 历史区间批量回补脚本
│   └── scheduler.py                    # Windows 计划任务管理（工作日 16:00 自动执行，断网停止待机）
│
├── results/                            # 复盘产物沉淀（Git 忽略，仅保留 .gitkeep）
│   ├── daily/manifest.json/.js         # 前端读取的复盘日期、温度档位与分数索引清单
│   ├── daily/indices_kline.json/.js    # 核心指数多周期 K 线共享包
│   ├── daily/YYYY-MM/YYYY-MM-DD/       # review_data.json/.js / stock_klines.js / review_report.md / csv
│   └── validation/                     # 专题历史区间回放对照报告
│
└── logs/                               # 按日滚动运行日志（Git 忽略）
```

## K 线加载与存储说明

- **HTTP 模式（推荐：`python web/server.py`）**：切换日期时不预加载整包 `stock_klines`，悬停连板天梯或打开分时/K 线弹窗时通过 `/api/stock_kline?code=&date=` 按需读取 `data/reference/kline_cache/`（缺失或过期时自动拉取并缓存）。
- **离线 `file://` 模式**：每日仅保留单份 `stock_klines.js`（不重复输出 `stock_klines.json`），直接双击 `web/index.html` 仍可查看多周期 K 线。
- **存储体量参考**（截至 39 个交易日实测）：总计约 **`646 MB`**（`.venv/` `~295 MB`、`results/` `~206 MB`、`data/` `~143 MB`、代码与配置 `< 2 MB`）；每日增量平均约 **`6.3 MB / 交易日`**（其中 `results/daily/.../stock_klines.js` 约 `3~5 MB` 为主要占比，`data/daily/*` 原始数据约 `1.2~1.6 MB / 日`）。

## 常用命令

```powershell
# 1. 日常盘后全流程（阶段1采集 + 阶段2局部1分钟分时 + 阶段3每日复盘报告）
.venv\Scripts\python.exe jobs\post_market_job.py

# 2. 仅重跑指定日期复盘报告（用 --watch 额外追踪指定概念）
.venv\Scripts\python.exe jobs\post_market_job.py --stage 3 --date 2026-12-24 --watch 华为昇腾,DeepSeek概念

# 3. 启动独立前端看板服务（推荐，支持 /api/stock_kline 按需加载与自动打开浏览器）
.venv\Scripts\python.exe web\server.py

# 4. 历史区间批量回补
.venv\Scripts\python.exe jobs\backfill_job.py --start 2026-12-01 --end 2026-12-24 --stage all

# 5. 查看或更新 Windows 盘后计划任务状态（工作日 16:00 自动运行）
.venv\Scripts\python.exe jobs\scheduler.py status
```
