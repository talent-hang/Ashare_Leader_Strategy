# AShare_Leader_Cycle

A 股短线实战复盘系统，聚焦 **龙头战法 + 双层情绪周期 + 精准主线识别 + 多周期 K 线与分时联动拆解**，包含 **分级数据底座（静态维表 + 个股/指数多周期 K 线缓存 + 每日动态事实表）、两阶段精准采集、主线题材簇与精准细分题材识别、连板天梯联动、四类核心角色拆解（兼容 20cm/30cm 弹性龙与主驱动标注）、1 分钟分时复盘画像以及题材内多股分时联动叠加图**，并提供与数据解耦的四板块盘后复盘终端。

## 项目结构

```text
AShare_Leader_Cycle/
├── config/                             # 规则、词典与调度配置
│   ├── collector.yaml                  # 采集参数、维表 TTL、白名单、目标池规则与 7 大指数（含 ths883418 微盘股指数）
│   ├── theme_taxonomy.yaml             # 题材噪音过滤、泛概念表、别名映射、科技亲和校验与同源热词关联
│   ├── theme_overrides.yaml            # 人工维护的核心主线个股映射与排除名单
│   ├── cycle_rules.yaml                # 双层情绪周期阈值、仓位风控矩阵与 8 大主线题材簇定义
│   ├── leader_rules.yaml               # 核心角色定位与退潮大面预警参数
│   └── schedule.yaml                   # 工作日 16:00 盘后自动化调度配置
│
├── data/                               # 分层数据底座（统一 Parquet / JSON 缓存）
│   ├── reference/                      # 【静态参考维表与 K 线缓存】
│   │   ├── trade_calendar.parquet      # A 股交易日历
│   │   ├── stock_taxonomy.parquet      # 个股申万 1/2/3 级行业、精准概念与东财市场热词
│   │   ├── concept_meta.parquet        # 同花顺概念成分股家数字典
│   │   ├── indices_kline.parquet       # 核心指数多周期 K 线（5m/15m/60m/daily）
│   │   └── kline_cache/                # 单股多周期 K 线按需缓存（tf_<code>.json）
│   └── daily/                          # 【每日动态事实表】（按交易日每日增长）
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
│   │   ├── taxonomy.py                 # 细分概念与申万三级行业聚合（含规则/抓取门面重导出）
│   │   ├── market_indices.py           # 核心指数日线四级兜底与多周期指数 K 线包更新
│   │   ├── ths_micro.py                # 同花顺微盘股指数（ths883418）日线/分时抓取与昨收辅助
│   │   ├── market_stats.py             # 热点行业、阶段二分时清单与每日情绪序列更新
│   │   ├── stock_klines.py             # 个股多周期 K 线抓取缓存（5m/15m/60m/日线）及单份 stock_klines.js 输出
│   │   ├── stage1_daily.py             # 阶段一盘后日级生态与指数多周期 K 线主控
│   │   ├── stage2_intraday.py          # 阶段二局部按需 1 分钟分时采集与合并
│   │   └── utils.py                    # 网络连通性检查、重试封装、代码标准化与数据落盘
│   ├── theme_radar.py                  # 主线雷达（8 大主线簇 + 精准细分题材 + 老主线退潮 + 潜力新题材）
│   ├── sentiment_cycle.py              # 双层情绪周期引擎（全市场 7 阶段 + 单主线 5 阶段）
│   ├── leader_selector.py              # 核心角色拆解（空间龙头/趋势中军/日内先锋/补涨/梯队/退潮预警）
│   ├── intraday_analyzer.py            # 1 分钟分时复盘画像（VWAP占比/触板回撤/早盘3分/大盘共振）
│   ├── position_advisor.py             # 市场周期与主线阶段 → 仓位上限与风控修正
│   └── reporting/                      # 复盘报告生成子包
│       ├── ladder_builder.py           # 全市场连板天梯图构建（与第三部分题材及人工名单严格对齐）
│       ├── payload_builder.py          # 看板紧凑 JSON/JS 数据载荷（含 30 日情绪/指数序列）与 manifest 更新
│       ├── markdown_writer.py          # 一～四部分盘后复盘 Markdown 与区间回放报告渲染
│       └── pipeline.py                 # 每日复盘主控流水线（含连续 3 日退潮剔除与 UI 标的 K 线补齐）
│
├── web/                                # 独立前端复盘看板（一～四核心板块，支持 HTTP 与 file:// 双模式）
│   ├── index.html                      # 单页复盘看板入口（日期切换、深浅主题、目录导航）
│   ├── assets/css/
│   │   ├── base.css                    # 主题变量、全局布局、顶部栏、徽章与 KPI 卡片样式
│   │   └── sections.css                # 板块、图表、天梯、联动叠加图、悬浮卡与弹窗样式
│   ├── assets/js/
│   │   ├── core.js                     # 共享状态、DOM 引用、格式化工具与双模式/按需 K 线加载
│   │   ├── charts_base.js              # 通用 SVG 折线/K 线面板、悬浮卡定位与十字线交互
│   │   ├── sections/overview.js        # 一、大盘总览、30 日演变、核心指数迷你 K 线与多周期悬浮卡
│   │   ├── sections/ladder.js          # 二、连板天梯图、首板模式切换与个股多周期 K 线悬浮卡
│   │   ├── sections/themes.js          # 三、主线题材簇、精准细分排行、老主线退潮与潜力新题材参考
│   │   ├── sections/linkage_panel.js   # 四、题材内多股分时联动叠加图与上涨顺序时间轴
│   │   ├── sections/roles_modal.js     # 四、级联筛选、角色明细表与 7 周期交互放大弹窗
│   │   └── app.js                      # 主协调器、日历/主题控制与页面生命周期引导
│   └── server.py                       # 多线程本地 HTTP 服务（额外提供 /api/stock_kline 按需读取 kline_cache）
│
├── jobs/                               # 命令行与自动化任务入口
│   ├── post_market_job.py              # 盘后主任务（联网校验 → 阶段1采集 → 阶段2分时 → 阶段3复盘）
│   ├── backfill_job.py                 # 历史区间批量回补脚本
│   └── scheduler.py                    # Windows 计划任务管理（工作日 16:00 自动执行，断网待机）
│
├── results/                            # 复盘产物沉淀（前后端分离）
│   ├── daily/manifest.json/.js         # 前端读取的复盘日期索引清单
│   ├── daily/indices_kline.json/.js    # 核心指数多周期 K 线共享包
│   ├── daily/YYYY-MM/YYYY-MM-DD/       # review_data.json/.js / stock_klines.js（单份，供离线 file://）/ review_report.md / csv
│   └── validation/                     # 专题历史区间回放对照报告
│
└── logs/                               # 按日滚动运行日志
```

## K 线加载策略说明

- **HTTP 模式（推荐：`python web/server.py`）**：切换日期时不预加载整包 `stock_klines`，悬停连板天梯或打开分时/K 线弹窗时通过 `/api/stock_kline?code=&date=` 按需读取 `data/reference/kline_cache/`（缺失或过期时自动拉取并缓存），页面切换更快。
- **离线 `file://` 模式**：仅保留单份 `stock_klines.js`（不再重复生成 `stock_klines.json`），直接双击 `web/index.html` 仍可正常查看多周期 K 线。

## 常用命令

```powershell
# 1. 日常盘后全流程（阶段1采集 + 阶段2局部1分钟分时 + 阶段3每日复盘报告）
.venv\Scripts\python.exe jobs\post_market_job.py

# 2. 仅重跑指定日期复盘报告（用 --watch 额外追踪指定概念）
.venv\Scripts\python.exe jobs\post_market_job.py --stage 3 --date 2026-12-22 --watch 华为昇腾,DeepSeek概念

# 3. 启动独立前端看板服务（推荐，支持 /api/stock_kline 按需加载与自动打开浏览器）
.venv\Scripts\python.exe web\server.py

# 4. 历史区间批量回补
.venv\Scripts\python.exe jobs\backfill_job.py --start 2026-12-01 --end 2026-12-22 --stage all

# 5. 查看或更新 Windows 盘后计划任务状态（工作日 16:00 自动运行）
.venv\Scripts\python.exe jobs\scheduler.py status
```
