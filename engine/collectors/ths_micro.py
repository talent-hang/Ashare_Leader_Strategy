"""同花顺微盘股指数（ths883418）日线与分时抓取及本地昨收辅助模块。"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

import pandas as pd
import requests

from ..paths import DAILY_BOARDS_DIR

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


