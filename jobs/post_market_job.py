"""盘后数据采集任务入口：执行「阶段一日级生态粗筛 + 阶段二局部按需 1 分钟分时」。

既可直接命令行手动运行，也可供后期 jobs/scheduler.py 或 Windows 任务计划定时调用。

示例用法:
  # 默认采集最近一个交易日的完整两阶段数据
  python jobs/post_market_job.py

  # 指定日期采集
  python jobs/post_market_job.py --date 2026-12-11

  # 仅跑阶段一（日级涨跌停生态 + 热点行业 + 分时目标清单）
  python jobs/post_market_job.py --stage 1

  # 仅跑阶段二（支持断点续传；加 --limit 10 可小规模快速验证）
  python jobs/post_market_job.py --stage 2 --limit 10

  # 强制覆盖当日已有缓存重跑
  python jobs/post_market_job.py --force
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
import time
from pathlib import Path

# 确保从任意工作目录运行都能正确导入项目包
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from engine.collectors import (  # noqa: E402
    get_latest_trade_date,
    get_trade_calendar,
    is_trade_date,
    run_stage1_daily,
    run_stage2_intraday,
)
from engine.collectors.utils import (  # noqa: E402
    NetworkOfflineError,
    check_network_connectivity,
    load_collector_config,
    setup_logger,
)
from engine.reporting import run_daily_engine  # noqa: E402


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="A股龙头战法盘后两阶段数据采集任务（日级粗筛 + 局部按需分时）"
    )
    parser.add_argument(
        "--date",
        type=str,
        default=None,
        help="目标交易日 (YYYY-MM-DD 或 YYYYMMDD)，默认自动取最近一个交易日",
    )
    parser.add_argument(
        "--stage",
        choices=["all", "1", "2", "3"],
        default="all",
        help="执行阶段: all=全流程(采集+分时+核心引擎复盘), 1=日级生态粗筛, 2=按需分时, 3=核心引擎与复盘报告",
    )
    parser.add_argument(
        "--watch",
        type=str,
        default=None,
        help="额外追踪的指定概念名称（多个用逗号分隔，如: 华为昇腾,光刻胶）",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="调试选项：限制阶段二最多抓取前 N 只股票的分时（指数不受限）",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="强制覆盖已有缓存数据重新抓取",
    )
    parser.add_argument(
        "--strict-today",
        action="store_true",
        help="自动化调度模式：仅当今天本身是交易日时才执行，非交易日直接安全退出",
    )
    return parser.parse_args(argv)


def _parse_date(date_str: str) -> dt.date:
    s = date_str.strip().replace("/", "-")
    if len(s) == 8 and s.isdigit():
        return dt.datetime.strptime(s, "%Y%m%d").date()
    return dt.datetime.strptime(s, "%Y-%m-%d").date()


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    t_start = time.time()

    today = dt.date.today()
    log_date = today.strftime("%Y-%m-%d")
    logger = setup_logger("post_market_job", log_date)
    cfg = load_collector_config()

    cal = get_trade_calendar(logger=logger)

    if args.date:
        target_date = _parse_date(args.date)
        if not is_trade_date(target_date, calendar=cal):
            logger.warning(
                "指定日期 %s 不是 A 股交易日，任务自动跳过。",
                target_date.strftime("%Y-%m-%d"),
            )
            return 0
    else:
        if args.strict_today and not is_trade_date(today, calendar=cal):
            logger.info(
                "今日 %s 为非交易日（--strict-today 模式），任务正常跳过。",
                today.strftime("%Y-%m-%d"),
            )
            return 0
        target_date = get_latest_trade_date(today, calendar=cal)

    logger.info(
        "启动盘后数据采集任务 | 目标交易日=%s | 阶段=%s | force=%s",
        target_date.strftime("%Y-%m-%d"),
        args.stage,
        args.force,
    )

    if args.stage in ("all", "1", "2") and not check_network_connectivity():
        logger.warning(
            "检测到当前电脑未联网，立即停止本次盘后任务（不覆盖本地数据），等待电脑联网后再自动/手动运行。"
        )
        return 2

    s1_res = None
    s2_res = None
    s3_res = None

    try:
        if args.stage in ("all", "1"):
            s1_res = run_stage1_daily(
                target_date, config=cfg, force=args.force, logger=logger
            )

        if args.stage in ("all", "2"):
            s2_res = run_stage2_intraday(
                target_date,
                config=cfg,
                force=args.force,
                limit=args.limit,
                logger=logger,
            )
    except NetworkOfflineError as exc:
        logger.warning("任务因电脑未联网已安全停止: %s", exc)
        return 2

    if args.stage in ("all", "3"):
        watch_list = (
            [x.strip() for x in args.watch.split(",") if x.strip()]
            if args.watch
            else None
        )
        s3_res = run_daily_engine(
            target_date.strftime("%Y-%m-%d"),
            extra_watch_concepts=watch_list,
            save_outputs=True,
        )

    elapsed = round(time.time() - t_start, 2)
    logger.info("================ 盘后采集任务摘要 (耗时 %.2fs) ================", elapsed)
    if s1_res:
        st = s1_res.daily_stats
        logger.info(
            "[阶段一] %s | 两市成交=%s亿 | 涨停=%d 炸板=%d(%.1f%%) 跌停=%d | 最高连板=%d板 | 一进二=%s",
            s1_res.trade_date,
            st.get("sh_sz_amount_yi"),
            s1_res.zt_count,
            s1_res.zb_count,
            st.get("zb_rate_pct", 0.0),
            s1_res.dt_count,
            st.get("max_lb", 0),
            f"{st['promo_rate_1to2_pct']}%" if st.get("promo_rate_1to2_pct") is not None else "N/A",
        )
        logger.info(
            "[细分概念主线] %s",
            ", ".join(s1_res.hot_concepts[:6]) or "无明显细分题材效应",
        )
        logger.info(
            "[热点行业] %s | 分时目标池: 股票 %d 只 + 指数 %d 个",
            ", ".join(s1_res.hot_industries[:6]) or "无",
            s1_res.target_stock_count,
            s1_res.target_index_count,
        )
    if s2_res:
        logger.info(
            "[阶段二] 总目标=%d | 新抓=%d | 缓存=%d | 空=%d | 失败=%d",
            s2_res.total_targets,
            s2_res.fetched_ok,
            s2_res.skipped_cached,
            s2_res.empty_or_missing,
            s2_res.failed,
        )
        if s2_res.stocks_merged_path:
            logger.info("[分时汇总] 个股: %s", s2_res.stocks_merged_path)
        if s2_res.indices_merged_path:
            logger.info("[分时汇总] 指数: %s", s2_res.indices_merged_path)
    if s3_res:
        logger.info(
            "[阶段三引擎] 全市场=%s(温度%.0f) | 建议仓位上限=%d%% | 主线Top3=%s",
            s3_res.market_sentiment.stage,
            s3_res.market_sentiment.score,
            s3_res.position_advice.max_total_position_pct,
            ", ".join(
                f"{t.concept}({s3_res.theme_cycles[t.concept].stage})"
                for t in s3_res.themes[:3]
            )
            or "无",
        )
        logger.info("[复盘报告] %s", s3_res.report_path)
        logger.info("[复盘数据] %s", s3_res.data_json_path)
        logger.info("[前端入口] %s (或运行 python web/server.py)", PROJECT_ROOT / "web" / "index.html")
        logger.info("[龙头候选] %s", s3_res.candidates_csv_path)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
