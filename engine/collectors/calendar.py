"""A 股交易日历模块（带本地 Parquet 缓存，避免每次运行重复拉取）。"""

from __future__ import annotations

import datetime as dt
import logging

import akshare as ak
import pandas as pd

from ..paths import TRADE_CALENDAR_PATH
from .utils import call_with_retry

CALENDAR_CACHE_PATH = TRADE_CALENDAR_PATH


def get_trade_calendar(
    *,
    force_refresh: bool = False,
    logger: logging.Logger | None = None,
) -> list[dt.date]:
    """获取升序排列的 A 股交易日列表，默认本地缓存 7 天。"""
    if not force_refresh and CALENDAR_CACHE_PATH.exists():
        mtime = dt.datetime.fromtimestamp(CALENDAR_CACHE_PATH.stat().st_mtime)
        if (dt.datetime.now() - mtime).days < 7:
            df = pd.read_parquet(CALENDAR_CACHE_PATH)
            return sorted(pd.to_datetime(df["trade_date"]).dt.date.tolist())

    df = call_with_retry(
        ak.calendar_trade_date_hist_sina,
        logger=logger,
        label="calendar_trade_date_hist_sina",
    )
    col = df.columns[0]
    out = pd.DataFrame({"trade_date": pd.to_datetime(df[col]).dt.strftime("%Y-%m-%d")})
    out = out.drop_duplicates().sort_values("trade_date").reset_index(drop=True)
    CALENDAR_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    out.to_parquet(CALENDAR_CACHE_PATH, index=False)
    return sorted(pd.to_datetime(out["trade_date"]).dt.date.tolist())


def is_trade_date(
    target_date: dt.date,
    *,
    calendar: list[dt.date] | None = None,
    logger: logging.Logger | None = None,
) -> bool:
    """判断指定日期是否为 A 股交易日。"""
    cal = calendar if calendar is not None else get_trade_calendar(logger=logger)
    return target_date in set(cal)


def get_latest_trade_date(
    reference_date: dt.date | None = None,
    *,
    calendar: list[dt.date] | None = None,
    logger: logging.Logger | None = None,
) -> dt.date:
    """获取不晚于 reference_date 的最近一个交易日。"""
    ref = reference_date or dt.date.today()
    cal = calendar if calendar is not None else get_trade_calendar(logger=logger)
    eligible = [d for d in cal if d <= ref]
    if not eligible:
        raise ValueError(f"交易日历中未找到 <= {ref} 的交易日")
    return eligible[-1]


def get_prev_trade_date(
    target_date: dt.date,
    *,
    calendar: list[dt.date] | None = None,
    logger: logging.Logger | None = None,
) -> dt.date:
    """获取 target_date 的上一个交易日。"""
    cal = calendar if calendar is not None else get_trade_calendar(logger=logger)
    prev = [d for d in cal if d < target_date]
    if not prev:
        raise ValueError(f"交易日历中未找到 < {target_date} 的交易日")
    return prev[-1]
