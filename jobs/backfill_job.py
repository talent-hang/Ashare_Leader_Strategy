"""历史区间批量回补脚本：一键回补指定日期区间的阶段一日级生态 + 阶段二去重分时数据。

示例用法:
  python jobs/backfill_job.py --start 2026-11-16 --end 2026-12-11
  python jobs/backfill_job.py --start 2026-11-16 --end 2026-12-11 --with-5m-fallback
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from engine.collectors import (  # noqa: E402
    get_latest_trade_date,
    get_trade_calendar,
    run_stage1_daily,
    run_stage2_intraday_batch,
)
from engine.collectors.utils import load_collector_config, setup_logger  # noqa: E402


def _parse_date(s: str) -> dt.date:
    s = s.strip().replace("/", "-")
    if len(s) == 8 and s.isdigit():
        return dt.datetime.strptime(s, "%Y%m%d").date()
    return dt.datetime.strptime(s, "%Y-%m-%d").date()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="批量回补历史交易日短线生态与局部按需分时数据")
    parser.add_argument("--start", required=True, help="开始日期 (YYYY-MM-DD)")
    parser.add_argument("--end", default=None, help="结束日期 (YYYY-MM-DD)，默认最近交易日")
    parser.add_argument(
        "--stage",
        choices=["all", "1", "2"],
        default="all",
        help="执行阶段: all / 1 / 2",
    )
    parser.add_argument(
        "--with-5m-fallback",
        action="store_true",
        help="对超出 1 分钟保留窗口的较早日期，补充抓取 5 分钟分时（新浪 5 分钟可回溯约 40 个交易日）",
    )
    parser.add_argument("--force", action="store_true", help="强制覆盖已有缓存")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    t0 = time.time()
    logger = setup_logger("backfill_job", dt.date.today().strftime("%Y-%m-%d"))
    cfg = load_collector_config()
    cal = get_trade_calendar(logger=logger)

    start_d = _parse_date(args.start)
    end_d = _parse_date(args.end) if args.end else get_latest_trade_date(calendar=cal)
    target_days = [d for d in cal if start_d <= d <= end_d]
    if not target_days:
        logger.warning("区间 %s ~ %s 内无交易日", start_d, end_d)
        return 0

    logger.info(
        "启动历史批量回补 | 区间=%s ~ %s | 共 %d 个交易日 | stage=%s",
        target_days[0],
        target_days[-1],
        len(target_days),
        args.stage,
    )

    if args.stage in ("all", "1"):
        for idx, td in enumerate(target_days, start=1):
            logger.info("--- 阶段一进度 [%d/%d] %s ---", idx, len(target_days), td)
            run_stage1_daily(td, config=cfg, force=args.force, logger=logger)

    if args.stage in ("all", "2"):
        # 新浪 1 分钟线通常保留最近 8~9 个交易日，优先只对最近 9 个交易日拉 1m（避免对 20 天前无谓请求）
        recent_1m_days = target_days[-9:]
        run_stage2_intraday_batch(
            recent_1m_days, period="1", config=cfg, force=args.force, logger=logger
        )
        if args.with_5m_fallback and len(target_days) > 9:
            older_days = target_days[:-8]  # 包含边界日 12-01（其早盘 1m 不全，用 5m 补齐全天）
            run_stage2_intraday_batch(
                older_days, period="5", config=cfg, force=args.force, logger=logger
            )

    logger.info("批量回补全部完成！总耗时 %.1fs", time.time() - t0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
