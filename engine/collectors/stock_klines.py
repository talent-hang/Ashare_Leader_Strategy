"""个股多周期 K 线抓取与缓存模块（5分钟/15分钟/60分钟/日线），供连板天梯图等悬浮K线交互使用。"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import datetime as dt
import json
import logging
from pathlib import Path
from typing import Any

import akshare as ak
import pandas as pd

from ..paths import DAILY_BOARDS_DIR, DATA_REF_DIR, RESULTS_DIR
from .utils import normalize_code, to_numeric_safe

STOCK_KLINE_CACHE_DIR = DATA_REF_DIR / "kline_cache"


def to_market_symbol(code: str) -> str:
    """将 6 位股票代码转换为新浪/腾讯带市场前缀代码（sh/sz/bj）。"""
    c = normalize_code(code)
    if c.startswith(("6", "900")):
        return f"sh{c}"
    if c.startswith(("4", "8", "92")):
        return f"bj{c}"
    return f"sz{c}"


def _resample_5m_to_tf(
    df_5m: pd.DataFrame,
    minutes: int,
    daily_prev_map: dict[str, float],
) -> list[dict[str, Any]]:
    """将 5 分钟 K 线聚合成 15m 或 60m K 线，首日首根涨跌幅优先锚定前一日收盘价。"""
    if df_5m is None or df_5m.empty:
        return []
    work = df_5m.sort_values("datetime").copy()
    tot = work["datetime"].dt.hour * 60 + work["datetime"].dt.minute
    if minutes <= 5:
        bucket_end = tot
    else:
        bucket_end = ((tot // minutes) + 1) * minutes
        bucket_end = bucket_end.where(~((tot % minutes == 0) & (tot > 570)), tot)
        bucket_end = bucket_end.clip(upper=900)
    work["bucket_key"] = (
        work["datetime"].dt.strftime("%Y-%m-%d ")
        + (bucket_end // 60).astype(str).str.zfill(2)
        + ":"
        + (bucket_end % 60).astype(str).str.zfill(2)
    )

    sorted_days = sorted(daily_prev_map.keys())
    prev_day_close: dict[str, float] = {}
    for i in range(1, len(sorted_days)):
        prev_day_close[sorted_days[i]] = daily_prev_map[sorted_days[i - 1]]

    bars: list[dict[str, Any]] = []
    prev_c: float | None = None
    for bkey, grp in work.groupby("bucket_key", sort=True):
        day_str = str(bkey)[:10]
        if prev_c is None and day_str in prev_day_close:
            prev_c = prev_day_close[day_str]
        op = round(float(grp["open"].iloc[0]), 2)
        hi = round(float(grp["high"].max()), 2)
        lo = round(float(grp["low"].min()), 2)
        cl = round(float(grp["close"].iloc[-1]), 2)
        amt = round(float(grp["amount"].sum()) / 1e8, 3)
        pct = round((cl - prev_c) / prev_c * 100.0, 2) if (prev_c and prev_c > 0) else None
        bars.append({"t": str(bkey), "o": op, "h": hi, "l": lo, "c": cl, "p": pct, "a": amt})
        prev_c = cl
    return bars


def _entry_needs_refresh(entry: dict[str, Any] | None, target_date: str) -> bool:
    """判断缓存或既有 K 线包是否缺失指定交易日（日线或 5 分钟线落后即需刷新）。"""
    if not entry or not isinstance(entry, dict):
        return True
    d_list = entry.get("daily") or []
    m5_list = entry.get("5m") or []
    if not d_list or str(d_list[-1].get("t", "")) < target_date:
        return True
    if not m5_list or str(m5_list[-1].get("t", ""))[:10] < target_date:
        return True
    return False


def _filter_entry_by_date(entry: dict[str, list[dict[str, Any]]], up_to_date: str) -> dict[str, list[dict[str, Any]]]:
    return {
        "5m": [b for b in (entry.get("5m") or []) if str(b.get("t", ""))[:10] <= up_to_date][-320:],
        "15m": [b for b in (entry.get("15m") or []) if str(b.get("t", ""))[:10] <= up_to_date][-160:],
        "60m": [b for b in (entry.get("60m") or []) if str(b.get("t", ""))[:10] <= up_to_date][-160:],
        "daily": [b for b in (entry.get("daily") or []) if str(b.get("t", "")) <= up_to_date][-360:],
    }


def fetch_stock_kline_entry(
    code: str,
    *,
    end_date: dt.date | None = None,
    daily_bars: int = 360,
    use_cache: bool = True,
    logger: logging.Logger | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """拉取单只个股 5m / 15m / 60m / 日线 K 线，并读写 reference/kline_cache。"""
    code6 = normalize_code(code)
    end_dt = end_date or dt.date.today()
    end_dash = end_dt.strftime("%Y-%m-%d")
    cache_path = STOCK_KLINE_CACHE_DIR / f"tf_{code6}.json"

    if use_cache and cache_path.exists():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            if not _entry_needs_refresh(cached, end_dash):
                return _filter_entry_by_date(cached, end_dash)
        except Exception:
            pass

    sym = to_market_symbol(code6)
    start_str = (end_dt - dt.timedelta(days=620)).strftime("%Y%m%d")
    end_str = end_dt.strftime("%Y%m%d")
    entry: dict[str, list[dict[str, Any]]] = {"5m": [], "15m": [], "60m": [], "daily": []}

    daily_close_map: dict[str, float] = {}
    try:
        dfd = ak.stock_zh_a_hist_tx(symbol=sym, start_date=start_str, end_date=end_str, adjust="qfq")
        if dfd is not None and not dfd.empty:
            dfd = dfd.copy()
            dfd["date_str"] = pd.to_datetime(dfd["date"]).dt.strftime("%Y-%m-%d")
            dfd = dfd[dfd["date_str"] <= end_dash].sort_values("date_str").reset_index(drop=True)
            for col in ("open", "high", "low", "close", "amount"):
                if col in dfd.columns:
                    dfd[col] = to_numeric_safe(dfd[col])
            dfd["prev_close"] = dfd["close"].shift(1)
            dfd["pct_chg"] = ((dfd["close"] - dfd["prev_close"]) / dfd["prev_close"] * 100.0).round(2)
            for _, r in dfd.tail(daily_bars).iterrows():
                if pd.isna(r.get("close")):
                    continue
                d_str = str(r["date_str"])
                cl_v = round(float(r["close"]), 2)
                daily_close_map[d_str] = cl_v
                entry["daily"].append(
                    {
                        "t": d_str,
                        "o": round(float(r["open"]), 2) if pd.notna(r.get("open")) else cl_v,
                        "h": round(float(r["high"]), 2) if pd.notna(r.get("high")) else cl_v,
                        "l": round(float(r["low"]), 2) if pd.notna(r.get("low")) else cl_v,
                        "c": cl_v,
                        "p": float(r["pct_chg"]) if pd.notna(r.get("pct_chg")) else None,
                        "a": round(float(r.get("amount", 0.0) or 0.0) / 1e8, 2),
                    }
                )
    except Exception as exc:
        if logger:
            logger.debug("拉取个股 %s 日线失败: %s", sym, exc)

    dfm_clean: pd.DataFrame | None = None
    try:
        dfm = ak.stock_zh_a_hist_min_sina(symbol=sym, period="5", adjust="")
        if dfm is not None and not dfm.empty:
            dfm = dfm.copy()
            time_col = "day" if "day" in dfm.columns else dfm.columns[0]
            dfm["datetime"] = pd.to_datetime(dfm[time_col], errors="coerce")
            for col in ("open", "high", "low", "close", "amount"):
                if col in dfm.columns:
                    dfm[col] = to_numeric_safe(dfm[col])
            dfm = dfm.dropna(subset=["datetime", "close"])
            dfm["date_str"] = dfm["datetime"].dt.strftime("%Y-%m-%d")
            dfm_clean = dfm[dfm["date_str"] <= end_dash].sort_values("datetime").reset_index(drop=True)
    except Exception as exc:
        if logger:
            logger.debug("拉取个股 %s 分钟线失败: %s", sym, exc)

    # 若腾讯日线在 16:05 收盘后暂未滚动到 end_dash，则从已有的 5 分钟线合成当日 OHLCV 日K，避免滞后一天
    if dfm_clean is not None and not dfm_clean.empty:
        day_bars = dfm_clean[dfm_clean["date_str"] == end_dash]
        if not day_bars.empty and (not entry["daily"] or str(entry["daily"][-1].get("t", "")) < end_dash):
            prev_c = float(entry["daily"][-1]["c"]) if entry["daily"] else None
            op_v = round(float(day_bars["open"].iloc[0]), 2) if pd.notna(day_bars["open"].iloc[0]) else round(float(day_bars["close"].iloc[0]), 2)
            hi_v = round(float(day_bars["high"].max()), 2)
            lo_v = round(float(day_bars["low"].min()), 2)
            cl_v = round(float(day_bars["close"].iloc[-1]), 2)
            amt_v = round(float(day_bars["amount"].fillna(0.0).sum()) / 1e8, 2) if "amount" in day_bars.columns else 0.0
            pct_v = round((cl_v - prev_c) / prev_c * 100.0, 2) if (prev_c and prev_c > 0) else None
            daily_close_map[end_dash] = cl_v
            entry["daily"].append({"t": end_dash, "o": op_v, "h": hi_v, "l": lo_v, "c": cl_v, "p": pct_v, "a": amt_v})
            entry["daily"] = entry["daily"][-daily_bars:]

        entry["5m"] = _resample_5m_to_tf(dfm_clean, 5, daily_close_map)[-320:]
        entry["15m"] = _resample_5m_to_tf(dfm_clean, 15, daily_close_map)[-160:]
        entry["60m"] = _resample_5m_to_tf(dfm_clean, 60, daily_close_map)[-160:]

    if entry["daily"] or entry["5m"]:
        try:
            STOCK_KLINE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(json.dumps(entry, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        except Exception:
            pass

    return _filter_entry_by_date(entry, end_dash)


def update_ladder_stock_klines(
    trade_date: dt.date,
    codes: list[str] | None = None,
    *,
    max_workers: int = 4,
    force: bool = False,
    logger: logging.Logger | None = None,
) -> Path | None:
    """为指定交易日的连板天梯涨停股批量生成并输出单份 stock_klines.js（供 file:// 离线打开；HTTP 模式下走 /api/stock_kline 按需读取 kline_cache）。"""
    date_dash = trade_date.strftime("%Y-%m-%d")
    month_str = trade_date.strftime("%Y-%m")
    if codes is None:
        zt_p = DAILY_BOARDS_DIR / date_dash / "zt_pool.parquet"
        if not zt_p.exists():
            return None
        df_zt = pd.read_parquet(zt_p)
        col = "code" if "code" in df_zt.columns else ("代码" if "代码" in df_zt.columns else "")
        if not col or df_zt.empty:
            return None
        codes = sorted({normalize_code(str(x)) for x in df_zt[col].dropna().tolist() if str(x).strip()})

    if not codes:
        return None

    out_dir = RESULTS_DIR / "daily" / month_str / date_dash
    out_dir.mkdir(parents=True, exist_ok=True)
    out_js = out_dir / "stock_klines.js"
    legacy_json = out_dir / "stock_klines.json"
    if legacy_json.exists():
        try:
            legacy_json.unlink()
        except Exception:
            pass

    existing: dict[str, Any] = {}
    todo: list[str] = []
    for c in codes:
        cache_p = STOCK_KLINE_CACHE_DIR / f"tf_{normalize_code(c)}.json"
        if not force and cache_p.exists():
            try:
                cached = json.loads(cache_p.read_text(encoding="utf-8"))
                if not _entry_needs_refresh(cached, date_dash):
                    existing[c] = _filter_entry_by_date(cached, date_dash)
                    continue
            except Exception:
                pass
        todo.append(c)

    if todo:
        if logger:
            logger.info("准备补齐 %s 连板天梯个股多周期 K 线: %d/%d 只...", date_dash, len(todo), len(codes))
        with ThreadPoolExecutor(max_workers=max(1, max_workers)) as pool:
            futs = {
                pool.submit(
                    fetch_stock_kline_entry,
                    c,
                    end_date=trade_date,
                    use_cache=not force,
                    logger=logger,
                ): c
                for c in todo
            }
            for fut in as_completed(futs):
                c = futs[fut]
                try:
                    res = fut.result()
                    if res and (res.get("daily") or res.get("5m")):
                        existing[c] = res
                except Exception as exc:
                    if logger:
                        logger.warning("抓取个股 %s K线包异常: %s", c, exc)

    compact = json.dumps(existing, ensure_ascii=False, separators=(",", ":"))
    out_js.write_text(
        f"window.__STOCK_KLINES__ = window.__STOCK_KLINES__ || {{}}; Object.assign(window.__STOCK_KLINES__, {compact});\n",
        encoding="utf-8",
    )
    if logger:
        logger.info("已输出单份连板天梯个股 K 线包 (%d 只): %s", len(existing), out_js)
    return out_js
