"""核心大盘指数日线抓取与四级兜底模块（腾讯日线 -> 腾讯实时 -> 新浪实时 -> 东财日线 -> 本地1m合成）。"""

from __future__ import annotations

import datetime as dt
import json
import logging
import re
from typing import Any

import akshare as ak
import pandas as pd
import requests

from ..paths import DAILY_BOARDS_DIR, DAILY_INTRADAY_DIR, INDICES_KLINE_PATH, RESULTS_DIR
from .utils import call_with_retry, to_numeric_safe


def _fetch_indices_tx_quote(
    indices_cfg: list[dict[str, str]],
    target_str: str,
    logger: logging.Logger,
) -> list[dict[str, Any]]:
    """兜底1：从腾讯实时行情接口 qt.gtimg.cn 获取当日大盘指数（含完整点位与成交额）。"""
    symbols = [item["symbol"] for item in indices_cfg if item.get("symbol")]
    if not symbols:
        return []
    name_map = {item["symbol"]: item["name"] for item in indices_cfg}
    url = f"https://qt.gtimg.cn/q={','.join(symbols)}"
    rows: list[dict[str, Any]] = []
    try:
        resp = requests.get(url, timeout=8)
        resp.raise_for_status()
        resp.encoding = "gbk"
        for line in resp.text.splitlines():
            if "=" not in line or "~" not in line:
                continue
            lhs, rhs = line.split("=", 1)
            sym = lhs.replace("v_", "").strip()
            parts = rhs.strip().strip('";').split("~")
            if len(parts) < 40 or sym not in name_map:
                continue
            ts = str(parts[30]).strip()
            if len(ts) >= 8 and ts[:8].isdigit():
                quote_date = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}"
                if quote_date != target_str:
                    continue
            price = float(parts[3] or 0.0)
            prev_close = float(parts[4] or 0.0)
            open_p = float(parts[5] or price)
            vol = float(parts[6] or 0.0)
            pct = float(parts[32] or 0.0)
            high_p = float(parts[33] or price)
            low_p = float(parts[34] or price)
            amt_wan = float(parts[37] or 0.0)
            if price <= 0:
                continue
            rows.append(
                {
                    "trade_date": target_str,
                    "symbol": sym,
                    "name": name_map[sym],
                    "open": open_p if open_p > 0 else price,
                    "high": high_p if high_p > 0 else price,
                    "low": low_p if low_p > 0 else price,
                    "close": price,
                    "prev_close": prev_close if prev_close > 0 else None,
                    "pct_chg": round(pct, 2),
                    "volume": vol,
                    "amount_yi": round(amt_wan / 10000.0, 2),
                }
            )
    except Exception as exc:
        logger.warning("腾讯指数实时兜底拉取失败: %s", exc)
    return rows


def _fetch_indices_sina_quote(
    indices_cfg: list[dict[str, str]],
    target_str: str,
    logger: logging.Logger,
) -> list[dict[str, Any]]:
    """兜底2：从新浪全量实时指数接口补齐当日大盘指数（含完整点位与成交额）。"""
    symbols = [item["symbol"] for item in indices_cfg if item.get("symbol")]
    if not symbols:
        return []
    name_map = {item["symbol"]: item["name"] for item in indices_cfg}
    url = f"https://hq.sinajs.cn/list={','.join(symbols)}"
    rows: list[dict[str, Any]] = []
    try:
        resp = requests.get(
            url,
            headers={"Referer": "https://finance.sina.com.cn"},
            timeout=8,
        )
        resp.raise_for_status()
        resp.encoding = "gbk"
        for line in resp.text.splitlines():
            if "=" not in line or "," not in line:
                continue
            lhs, rhs = line.split("=", 1)
            sym = lhs.replace("var hq_str_", "").strip()
            parts = rhs.strip().strip('";').split(",")
            if len(parts) < 31 or sym not in name_map:
                continue
            quote_date = str(parts[30]).strip()[:10]
            if len(quote_date) == 10 and quote_date != target_str:
                continue
            open_p = float(parts[1] or 0.0)
            prev_close = float(parts[2] or 0.0)
            price = float(parts[3] or 0.0)
            high_p = float(parts[4] or price)
            low_p = float(parts[5] or price)
            vol = float(parts[8] or 0.0)
            amt_yuan = float(parts[9] or 0.0)
            if price <= 0:
                continue
            pct = (
                round((price - prev_close) / prev_close * 100.0, 2)
                if prev_close > 0
                else 0.0
            )
            rows.append(
                {
                    "trade_date": target_str,
                    "symbol": sym,
                    "name": name_map[sym],
                    "open": open_p if open_p > 0 else price,
                    "high": high_p if high_p > 0 else price,
                    "low": low_p if low_p > 0 else price,
                    "close": price,
                    "prev_close": prev_close if prev_close > 0 else None,
                    "pct_chg": pct,
                    "volume": vol,
                    "amount_yi": round(amt_yuan / 1e8, 2),
                }
            )
    except Exception as exc:
        logger.warning("新浪指数实时兜底拉取失败: %s", exc)
    return rows


def _fetch_indices_em_daily(
    indices_cfg: list[dict[str, str]],
    target_date: dt.date,
    logger: logging.Logger,
) -> list[dict[str, Any]]:
    """兜底3：按缺失指数逐个尝试东财日线接口（支持历史日与最新日）。"""
    start_str = (target_date - dt.timedelta(days=12)).strftime("%Y%m%d")
    end_str = target_date.strftime("%Y%m%d")
    target_str = target_date.strftime("%Y-%m-%d")
    rows: list[dict[str, Any]] = []
    for item in indices_cfg:
        symbol = item["symbol"]
        name = item["name"]
        try:
            df = ak.index_zh_daily_em(
                symbol=symbol, start_date=start_str, end_date=end_str
            )
            if df is None or df.empty:
                continue
            df = df.copy()
            df["date_str"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
            df = df.sort_values("date_str").reset_index(drop=True)
            df["prev_close"] = to_numeric_safe(df["close"]).shift(1)
            df["pct_chg"] = (
                (to_numeric_safe(df["close"]) - df["prev_close"])
                / df["prev_close"]
                * 100.0
            ).round(2)
            day_rows = df[df["date_str"] == target_str]
            if day_rows.empty:
                continue
            r = day_rows.iloc[-1]
            amount_val = float(r.get("amount", 0.0) or 0.0)
            rows.append(
                {
                    "trade_date": target_str,
                    "symbol": symbol,
                    "name": name,
                    "open": float(r["open"]),
                    "high": float(r["high"]),
                    "low": float(r["low"]),
                    "close": float(r["close"]),
                    "prev_close": (
                        float(r["prev_close"]) if pd.notna(r["prev_close"]) else None
                    ),
                    "pct_chg": (
                        float(r["pct_chg"]) if pd.notna(r["pct_chg"]) else None
                    ),
                    "volume": float(r.get("volume", 0.0) or 0.0),
                    "amount_yi": round(amount_val / 1e8, 2),
                }
            )
        except Exception as exc:
            logger.warning("东财指数 %s 日线兜底失败: %s", symbol, exc)
    return rows


def _prev_close_lookup(target_str: str) -> dict[str, float]:
    """读取目标日期之前最近一份 indices_daily.parquet 的收盘价，供合成日线兜底计算涨跌幅。"""
    prev_close_map: dict[str, float] = {}
    prev_files = sorted(
        p for p in DAILY_BOARDS_DIR.glob("*/indices_daily.parquet")
        if p.parent.name < target_str
    )
    if prev_files:
        try:
            prev_df = pd.read_parquet(prev_files[-1])
            if not prev_df.empty and "symbol" in prev_df.columns and "close" in prev_df.columns:
                for _, pr in prev_df.iterrows():
                    if pd.notna(pr.get("close")):
                        prev_close_map[str(pr["symbol"])] = float(pr["close"])
        except Exception:
            pass
    return prev_close_map


def _fetch_indices_from_intraday_1m(
    indices_cfg: list[dict[str, str]],
    target_str: str,
    logger: logging.Logger,
) -> list[dict[str, Any]]:
    """终极兜底4：若本地已有阶段二 1 分钟分时（all_indices_1m.parquet），合成为当日日线。"""
    p_1m = DAILY_INTRADAY_DIR / target_str / "all_indices_1m.parquet"
    if not p_1m.exists():
        return []
    try:
        df_1m = pd.read_parquet(p_1m)
    except Exception as exc:
        logger.warning("读取本地指数分时兜底失败: %s", exc)
        return []
    if df_1m.empty or "symbol" not in df_1m.columns:
        return []

    prev_close_map = _prev_close_lookup(target_str)

    rows: list[dict[str, Any]] = []
    for item in indices_cfg:
        sym = item["symbol"]
        sub = df_1m[df_1m["symbol"] == sym]
        if sub.empty:
            continue
        sub = sub.sort_values("datetime")
        open_p = float(sub.iloc[0]["open"])
        close_p = float(sub.iloc[-1]["close"])
        high_p = float(sub["high"].max())
        low_p = float(sub["low"].min())
        vol = float(sub["volume"].sum()) if "volume" in sub.columns else 0.0
        amt = float(sub["amount"].sum()) if "amount" in sub.columns else 0.0
        prev_c = prev_close_map.get(sym)
        pct = (
            round((close_p - prev_c) / prev_c * 100.0, 2)
            if (prev_c is not None and prev_c > 0)
            else None
        )
        rows.append(
            {
                "trade_date": target_str,
                "symbol": sym,
                "name": item["name"],
                "open": open_p,
                "high": high_p,
                "low": low_p,
                "close": close_p,
                "prev_close": prev_c,
                "pct_chg": pct,
                "volume": vol,
                "amount_yi": round(amt / 1e8, 2),
            }
        )
    return rows


_THS_HEADERS = {"Referer": "https://q.10jqka.com.cn/", "User-Agent": "Mozilla/5.0"}


def _fetch_ths_from_intraday(
    indices_cfg: list[dict[str, str]],
    target_str: str,
    logger: logging.Logger,
) -> list[dict[str, Any]]:
    """同花顺指数兜底：当盘后日线文件尚未更新时，用同花顺最新 1 分钟分时与 pre 昨收合成当日日线。"""
    ths_items = [item for item in indices_cfg if item.get("symbol", "").startswith("ths")]
    if not ths_items:
        return []
    prev_close_map = _prev_close_lookup(target_str)
    rows: list[dict[str, Any]] = []
    for item in ths_items:
        sym = item["symbol"]
        try:
            d_ths, pre_ths, df_1m = fetch_ths_micro_intraday_df(sym)
            if d_ths != target_str or df_1m.empty:
                continue
            df_1m = df_1m.sort_values("datetime")
            open_p = float(df_1m.iloc[0]["open"])
            close_p = float(df_1m.iloc[-1]["close"])
            high_p = float(df_1m["high"].max())
            low_p = float(df_1m["low"].min())
            vol = float(df_1m["volume"].sum()) if "volume" in df_1m.columns else 0.0
            amt = float(df_1m["amount"].sum()) if "amount" in df_1m.columns else 0.0
            prev_c = pre_ths if (pre_ths is not None and pre_ths > 0) else prev_close_map.get(sym)
            pct = (
                round((close_p - prev_c) / prev_c * 100.0, 2)
                if (prev_c is not None and prev_c > 0)
                else None
            )
            rows.append(
                {
                    "trade_date": target_str,
                    "symbol": sym,
                    "name": item["name"],
                    "open": open_p,
                    "high": high_p,
                    "low": low_p,
                    "close": close_p,
                    "prev_close": prev_c,
                    "pct_chg": pct,
                    "volume": vol,
                    "amount_yi": round(amt / 1e8, 2),
                }
            )
        except Exception as exc:
            logger.warning("同花顺指数 %s 分时兜底日线失败: %s", sym, exc)
    return rows


def _parse_ths_jsonp(text: str) -> dict[str, Any]:
    m = re.search(r"\((\{.*\})\)\s*;?\s*$", str(text or ""), re.S)
    return json.loads(m.group(1)) if m else {}


def fetch_ths_micro_daily_df(
    symbol: str = "ths883418",
    *,
    years: tuple[str, ...] = ("2024", "2025", "2026", "last"),
) -> pd.DataFrame:
    """从同花顺 d.10jqka.com.cn 获取微盘股指数(48_883418)日线 OHLCV 序列。"""
    ths_code = symbol.replace("ths", "")
    prefix = f"48_{ths_code}"
    row_by_date: dict[str, dict[str, Any]] = {}
    for yr in years:
        url = f"https://d.10jqka.com.cn/v6/line/{prefix}/01/{yr}.js"
        try:
            r = requests.get(url, headers=_THS_HEADERS, timeout=8)
            if r.status_code != 200:
                continue
            payload = _parse_ths_jsonp(r.text)
            for item in str(payload.get("data", "")).split(";"):
                if not item:
                    continue
                parts = item.split(",")
                if len(parts) < 7 or len(parts[0]) != 8:
                    continue
                d_raw = parts[0]
                d_str = f"{d_raw[:4]}-{d_raw[4:6]}-{d_raw[6:8]}"
                row_by_date[d_str] = {
                    "date_str": d_str,
                    "open": float(parts[1]),
                    "high": float(parts[2]),
                    "low": float(parts[3]),
                    "close": float(parts[4]),
                    "volume": float(parts[5] or 0.0),
                    "amount": float(parts[6] or 0.0),
                }
        except Exception:
            continue
    if not row_by_date:
        return pd.DataFrame()
    df = pd.DataFrame(sorted(row_by_date.values(), key=lambda x: x["date_str"]))
    df["prev_close"] = df["close"].shift(1)
    df["pct_chg"] = ((df["close"] - df["prev_close"]) / df["prev_close"] * 100.0).round(2)
    return df


def fetch_ths_micro_intraday_df(
    symbol: str = "ths883418",
) -> tuple[str, float | None, pd.DataFrame]:
    """从同花顺 d.10jqka.com.cn 获取微盘股指数(48_883418)最新交易日 1 分钟分时。"""
    ths_code = symbol.replace("ths", "")
    prefix = f"48_{ths_code}"
    url = f"https://d.10jqka.com.cn/v6/time/{prefix}/last.js"
    r = requests.get(url, headers=_THS_HEADERS, timeout=8)
    r.raise_for_status()
    payload = _parse_ths_jsonp(r.text)
    info = payload.get(prefix, {})
    d_raw = str(info.get("date", "")).strip()
    if len(d_raw) != 8:
        return "", None, pd.DataFrame()
    date_str = f"{d_raw[:4]}-{d_raw[4:6]}-{d_raw[6:8]}"
    pre_close = float(info["pre"]) if info.get("pre") else None
    rows: list[dict[str, Any]] = []
    for item in str(info.get("data", "")).split(";"):
        if not item:
            continue
        parts = item.split(",")
        if len(parts) < 5 or len(parts[0]) < 4:
            continue
        hhmm = parts[0]
        dt_str = f"{date_str} {hhmm[:2]}:{hhmm[2:4]}:00"
        px = float(parts[1])
        rows.append(
            {
                "symbol": symbol,
                "datetime": pd.to_datetime(dt_str),
                "open": px,
                "high": px,
                "low": px,
                "close": px,
                "volume": float(parts[4] or 0.0),
                "amount": float(parts[2] or 0.0),
            }
        )
    if not rows:
        return date_str, pre_close, pd.DataFrame()
    return date_str, pre_close, pd.DataFrame(rows).sort_values("datetime").reset_index(drop=True)


def _resample_intraday_to_tf_bars(
    df_1m: pd.DataFrame,
    minutes: int,
    prev_close: float | None = None,
) -> list[dict[str, Any]]:
    """将 1 分钟指数序列聚合为 5m / 15m / 60m K 线，首根涨跌幅以 prev_close 为基准。"""
    if df_1m is None or df_1m.empty:
        return []
    work = df_1m.sort_values("datetime").copy()
    hh = work["datetime"].dt.hour
    mm = work["datetime"].dt.minute
    tot = hh * 60 + mm
    bucket_end = ((tot // minutes) + 1) * minutes
    # 整点/收盘对齐（09:30 并入首个桶，11:30 / 15:00 归入上一交易桶）
    bucket_end = bucket_end.where(~((tot % minutes == 0) & (tot > 570)), tot)
    bucket_end = bucket_end.clip(upper=900)
    work["bucket_key"] = (
        work["datetime"].dt.strftime("%Y-%m-%d ")
        + (bucket_end // 60).astype(str).str.zfill(2)
        + ":"
        + (bucket_end % 60).astype(str).str.zfill(2)
    )
    bars: list[dict[str, Any]] = []
    prev_c = prev_close
    for bkey, grp in work.groupby("bucket_key", sort=True):
        op = round(float(grp["open"].iloc[0]), 2)
        hi = round(float(grp["high"].max()), 2)
        lo = round(float(grp["low"].min()), 2)
        cl = round(float(grp["close"].iloc[-1]), 2)
        amt = round(float(grp["amount"].sum()) / 1e8, 2)
        pct = round((cl - prev_c) / prev_c * 100.0, 2) if (prev_c and prev_c > 0) else None
        bars.append({"t": bkey, "o": op, "h": hi, "l": lo, "c": cl, "p": pct, "a": amt})
        prev_c = cl
    return bars


def fetch_indices_daily(
    indices_cfg: list[dict[str, str]],
    target_date: dt.date,
    *,
    is_latest: bool = False,
    max_retries: int,
    backoff_sec: float,
    logger: logging.Logger,
) -> pd.DataFrame:
    """拉取核心大盘指数当日日线，按指数逐一补全：腾讯日线 -> 腾讯实时 -> 新浪实时 -> 东财日线 -> 本地1m分时。"""
    start_str = (target_date - dt.timedelta(days=12)).strftime("%Y%m%d")
    end_str = target_date.strftime("%Y%m%d")
    target_str = target_date.strftime("%Y-%m-%d")

    row_map: dict[str, dict[str, Any]] = {}
    for item in indices_cfg:
        symbol = item["symbol"]
        name = item["name"]
        try:
            if symbol.startswith("ths"):
                df = fetch_ths_micro_daily_df(symbol)
            else:
                df = call_with_retry(
                    lambda s=symbol: ak.index_zh_daily_tx(
                        symbol=s, start_date=start_str, end_date=end_str
                    ),
                    max_retries=max_retries,
                    backoff_sec=backoff_sec,
                    logger=logger,
                    label=f"index_zh_daily_tx({symbol})",
                )
            if df is None or df.empty:
                continue
            df = df.copy()
            if "date_str" not in df.columns:
                df["date_str"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
                df = df.sort_values("date_str").reset_index(drop=True)
                df["prev_close"] = to_numeric_safe(df["close"]).shift(1)
                df["pct_chg"] = (
                    (to_numeric_safe(df["close"]) - df["prev_close"])
                    / df["prev_close"]
                    * 100.0
                ).round(2)

            day_rows = df[df["date_str"] == target_str]
            if day_rows.empty:
                continue
            r = day_rows.iloc[-1]
            amount_val = float(r.get("amount", 0.0) or 0.0)
            row_map[symbol] = {
                "trade_date": target_str,
                "symbol": symbol,
                "name": name,
                "open": float(r["open"]),
                "high": float(r["high"]),
                "low": float(r["low"]),
                "close": float(r["close"]),
                "prev_close": (
                    float(r["prev_close"]) if pd.notna(r["prev_close"]) else None
                ),
                "pct_chg": (
                    float(r["pct_chg"]) if pd.notna(r["pct_chg"]) else None
                ),
                "volume": float(r.get("volume", 0.0) or 0.0),
                "amount_yi": round(amount_val / 1e8, 2),
            }
        except Exception as exc:
            logger.warning("指数 %s 日线拉取失败: %s", symbol, exc)

    def _missing_items(include_ths: bool = False) -> list[dict[str, str]]:
        return [
            item
            for item in indices_cfg
            if item.get("symbol")
            and (include_ths or not item["symbol"].startswith("ths"))
            and item["symbol"] not in row_map
        ]

    allow_realtime = is_latest or target_date == dt.date.today()

    missing_ths = [
        item for item in _missing_items(include_ths=True)
        if item["symbol"].startswith("ths")
    ]
    if missing_ths and allow_realtime:
        logger.info(
            "同花顺日线缺少 %s 的 %d 个指数，启用同花顺分时接口兜底...",
            target_str,
            len(missing_ths),
        )
        for rec in _fetch_ths_from_intraday(missing_ths, target_str, logger=logger):
            row_map[rec["symbol"]] = rec

    missing = _missing_items()
    if missing and allow_realtime:
        logger.info(
            "index_zh_daily_tx 缺少 %s 的 %d 个指数日线，启用腾讯实时指数快照兜底...",
            target_str,
            len(missing),
        )
        for rec in _fetch_indices_tx_quote(missing, target_str, logger=logger):
            row_map[rec["symbol"]] = rec

    missing = _missing_items()
    if missing and allow_realtime:
        logger.info(
            "腾讯实时快照仍缺 %d 个指数，启用新浪实时指数快照兜底...",
            len(missing),
        )
        for rec in _fetch_indices_sina_quote(missing, target_str, logger=logger):
            row_map[rec["symbol"]] = rec

    missing = _missing_items()
    if missing:
        logger.info(
            "实时快照仍缺 %d 个指数，启用东财日线接口兜底...",
            len(missing),
        )
        for rec in _fetch_indices_em_daily(missing, target_date, logger=logger):
            row_map[rec["symbol"]] = rec

    missing = _missing_items(include_ths=True)
    if missing:
        logger.info(
            "在线接口仍缺 %d 个指数，尝试从本地 1 分钟分时兜底合成...",
            len(missing),
        )
        for rec in _fetch_indices_from_intraday_1m(missing, target_str, logger=logger):
            row_map[rec["symbol"]] = rec

    ordered_rows = [
        row_map[item["symbol"]]
        for item in indices_cfg
        if item.get("symbol") and item["symbol"] in row_map
    ]
    return pd.DataFrame(ordered_rows)


def update_indices_kline_bundle(
    indices_cfg: list[dict[str, str]],
    *,
    end_date: dt.date | None = None,
    daily_lookback_days: int = 750,
    min_bar_limit: int = 160,
    min_5m_limit: int = 640,
    logger: logging.Logger | None = None,
) -> dict[str, Any]:
    """拉取各核心指数多周期 K 线（5分钟/15分钟/60分钟/日线），缓存至 reference 并输出前端共享 JSON/JS。"""
    end_dt = end_date or dt.date.today()
    start_str = (end_dt - dt.timedelta(days=daily_lookback_days)).strftime("%Y%m%d")
    end_str = end_dt.strftime("%Y%m%d")

    bundle: dict[str, dict[str, list[dict[str, Any]]]] = {}
    flat_rows: list[dict[str, Any]] = []

    # 读入既有共享缓存以便对仅返回当日分时的指数(如 ths883418)累计保留多日 5m/15m/60m K线
    existing_bundle: dict[str, Any] = {}
    existing_json_path = RESULTS_DIR / "daily" / "indices_kline.json"
    if existing_json_path.exists():
        try:
            existing_bundle = json.loads(existing_json_path.read_text(encoding="utf-8"))
        except Exception:
            existing_bundle = {}

    end_dash = end_dt.strftime("%Y-%m-%d")
    daily_fallback_rows: dict[str, dict[str, Any]] = {}
    snap_p = DAILY_BOARDS_DIR / end_dash / "indices_daily.parquet"
    if snap_p.exists():
        try:
            snap_df = pd.read_parquet(snap_p)
            for _, sr in snap_df.iterrows():
                s_sym = str(sr.get("symbol", "")).strip()
                if s_sym and pd.notna(sr.get("close")):
                    daily_fallback_rows[s_sym] = {
                        "t": end_dash,
                        "o": round(float(sr["open"]), 2),
                        "h": round(float(sr["high"]), 2),
                        "l": round(float(sr["low"]), 2),
                        "c": round(float(sr["close"]), 2),
                        "p": round(float(sr["pct_chg"]), 2) if pd.notna(sr.get("pct_chg")) else None,
                        "a": round(float(sr["amount_yi"]), 1) if pd.notna(sr.get("amount_yi")) else None,
                    }
        except Exception:
            pass

    for item in indices_cfg:
        sym = item.get("symbol", "")
        if not sym:
            continue
        entry: dict[str, list[dict[str, Any]]] = {"5m": [], "15m": [], "60m": [], "daily": []}

        if sym.startswith("ths"):
            try:
                dfd = fetch_ths_micro_daily_df(sym)
                if dfd is not None and not dfd.empty:
                    dfd = dfd[dfd["date_str"] <= end_dash].tail(520)
                    for _, r in dfd.iterrows():
                        rec = {
                            "t": str(r["date_str"]),
                            "o": round(float(r["open"]), 2),
                            "h": round(float(r["high"]), 2),
                            "l": round(float(r["low"]), 2),
                            "c": round(float(r["close"]), 2),
                            "p": float(r["pct_chg"]) if pd.notna(r["pct_chg"]) else None,
                            "a": round(float(r.get("amount", 0.0) or 0.0) / 1e8, 1),
                        }
                        entry["daily"].append(rec)
                        flat_rows.append({"symbol": sym, "tf": "daily", **rec})
            except Exception as exc:
                if logger:
                    logger.warning("拉取 %s 同花顺日线 K 线失败: %s", sym, exc)
            if (not entry["daily"] or entry["daily"][-1]["t"] < end_dash) and sym in daily_fallback_rows:
                fb_rec = daily_fallback_rows[sym]
                entry["daily"].append(fb_rec)
                flat_rows.append({"symbol": sym, "tf": "daily", **fb_rec})

            # 从本地或最新 1 分钟分时合成并累计 5m / 15m / 60m
            day_frames: dict[str, pd.DataFrame] = {}
            for p_1m in sorted(DAILY_INTRADAY_DIR.glob("*/all_indices_1m.parquet"))[-15:]:
                td_str = p_1m.parent.name
                if td_str > end_dt.strftime("%Y-%m-%d"):
                    continue
                try:
                    d1 = pd.read_parquet(p_1m)
                    sub = d1[d1["symbol"] == sym]
                    if not sub.empty:
                        day_frames[td_str] = sub
                except Exception:
                    continue
            try:
                d_ths, pre_ths, df_ths_1m = fetch_ths_micro_intraday_df(sym)
                if d_ths and d_ths <= end_dt.strftime("%Y-%m-%d") and not df_ths_1m.empty:
                    day_frames[d_ths] = df_ths_1m
            except Exception as exc:
                if logger:
                    logger.warning("拉取 %s 同花顺分时失败: %s", sym, exc)

            daily_prev_map = {b["t"]: b["c"] for b in entry["daily"]}
            prev_dates = sorted(daily_prev_map.keys())
            for mins, tf_key, lim in ((5, "5m", min_5m_limit), (15, "15m", min_bar_limit), (60, "60m", min_bar_limit)):
                merged_map: dict[str, dict[str, Any]] = {
                    str(b["t"]): b for b in (existing_bundle.get(sym, {}).get(tf_key) or []) if b.get("t")
                }
                for td_str in sorted(day_frames.keys()):
                    idx_pos = prev_dates.index(td_str) - 1 if td_str in daily_prev_map else -1
                    pc = daily_prev_map[prev_dates[idx_pos]] if idx_pos >= 0 else None
                    for b in _resample_intraday_to_tf_bars(day_frames[td_str], mins, prev_close=pc):
                        merged_map[b["t"]] = b
                bars_sorted = [merged_map[k] for k in sorted(merged_map.keys()) if k[:10] <= end_dt.strftime("%Y-%m-%d")][-lim:]
                entry[tf_key] = bars_sorted
                for b in bars_sorted:
                    flat_rows.append({"symbol": sym, "tf": tf_key, **b})

            bundle[sym] = entry
            continue

        # 1. 日线（近 2 年约 500 根，前端可直接聚合周线、月线，且支持任意日期向前拖动）
        try:
            dfd = ak.index_zh_daily_tx(symbol=sym, start_date=start_str, end_date=end_str)
            if dfd is not None and not dfd.empty:
                dfd = dfd.copy()
                dfd["date_str"] = pd.to_datetime(dfd["date"]).dt.strftime("%Y-%m-%d")
                dfd = dfd.sort_values("date_str").reset_index(drop=True)
                dfd["prev_close"] = to_numeric_safe(dfd["close"]).shift(1)
                dfd["pct_chg"] = (
                    (to_numeric_safe(dfd["close"]) - dfd["prev_close"]) / dfd["prev_close"] * 100.0
                ).round(2)
                for _, r in dfd.tail(520).iterrows():
                    rec = {
                        "t": str(r["date_str"]),
                        "o": round(float(r["open"]), 2),
                        "h": round(float(r["high"]), 2),
                        "l": round(float(r["low"]), 2),
                        "c": round(float(r["close"]), 2),
                        "p": round(float(r["pct_chg"]), 2) if pd.notna(r["pct_chg"]) else None,
                        "a": round(float(r.get("amount", 0.0) or 0.0) / 1e8, 1),
                    }
                    entry["daily"].append(rec)
                    flat_rows.append({"symbol": sym, "tf": "daily", **rec})
        except Exception as exc:
            if logger:
                logger.warning("拉取 %s 日线 K 线失败: %s", sym, exc)

        if (not entry["daily"] or entry["daily"][-1]["t"] < end_dash) and sym in daily_fallback_rows:
            fb_rec = daily_fallback_rows[sym]
            entry["daily"].append(fb_rec)
            flat_rows.append({"symbol": sym, "tf": "daily", **fb_rec})

        # 2. 5分钟 / 15分钟 / 60分钟 K 线（新浪分钟接口）
        for period, key, limit in (("5", "5m", min_5m_limit), ("15", "15m", min_bar_limit), ("60", "60m", min_bar_limit)):
            try:
                dfm = ak.stock_zh_a_hist_min_sina(symbol=sym, period=period, adjust="")
                if dfm is not None and not dfm.empty:
                    dfm = dfm.copy()
                    for col in ("open", "high", "low", "close", "amount"):
                        dfm[col] = to_numeric_safe(dfm[col])
                    dfm = dfm.dropna(subset=["close"]).sort_values("day").reset_index(drop=True)
                    dfm["prev_close"] = dfm["close"].shift(1)
                    dfm["pct_chg"] = ((dfm["close"] - dfm["prev_close"]) / dfm["prev_close"] * 100.0).round(2)
                    for _, r in dfm.tail(limit).iterrows():
                        t_str = str(r["day"]).strip()
                        if len(t_str) >= 16:
                            t_str = t_str[:16]
                        rec = {
                            "t": t_str,
                            "o": round(float(r["open"]), 2),
                            "h": round(float(r["high"]), 2),
                            "l": round(float(r["low"]), 2),
                            "c": round(float(r["close"]), 2),
                            "p": round(float(r["pct_chg"]), 2) if pd.notna(r["pct_chg"]) else None,
                            "a": round(float(r.get("amount", 0.0) or 0.0) / 1e8, 2),
                        }
                        entry[key].append(rec)
                        flat_rows.append({"symbol": sym, "tf": key, **rec})
            except Exception as exc:
                if logger:
                    logger.warning("拉取 %s %s K 线失败: %s", sym, key, exc)

        bundle[sym] = entry

    if flat_rows:
        INDICES_KLINE_PATH.parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame(flat_rows).to_parquet(INDICES_KLINE_PATH, index=False)

    daily_root = RESULTS_DIR / "daily"
    daily_root.mkdir(parents=True, exist_ok=True)
    compact = json.dumps(bundle, ensure_ascii=False, separators=(",", ":"))
    (daily_root / "indices_kline.json").write_text(compact, encoding="utf-8")
    (daily_root / "indices_kline.js").write_text(
        f"window.__INDEX_KLINES__ = {compact};\n",
        encoding="utf-8",
    )
    if logger:
        logger.info("已更新多周期指数 K 线包 (%d 个指数): %s", len(bundle), daily_root / "indices_kline.json")
    return bundle
