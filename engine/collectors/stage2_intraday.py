"""阶段二：基于阶段一筛选的目标清单，局部按需拉取 1 分钟分时数据。

存储优化：
- 断点续传直接检查单日合并表 all_stocks_1m.parquet / all_indices_1m.parquet 中已存在的 symbol；
- 新抓取结果自动与已有合并表增量合并去重；
- 合并完成后默认清理单票/单指数碎片文件（cleanup_shards_after_merge=true），保持数据目录清爽。
"""

from __future__ import annotations

import datetime as dt
import logging
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import akshare as ak
import pandas as pd

from ..paths import DAILY_INTRADAY_DIR
from .market_indices import fetch_ths_micro_intraday_df
from .stock_klines import update_ladder_stock_klines
from .utils import (
    call_with_retry,
    load_collector_config,
    normalize_code,
    save_dataframe,
    to_numeric_safe,
)


@dataclass
class Stage2Result:
    trade_date: str
    total_targets: int
    fetched_ok: int
    skipped_cached: int
    empty_or_missing: int
    failed: int
    stocks_merged_path: Path | None
    indices_merged_path: Path | None


def _clean_sina_min_df(
    raw_df: pd.DataFrame, *, symbol: str, target_date_str: str
) -> pd.DataFrame:
    """清洗新浪分钟线并切片出目标交易日数据。"""
    if raw_df is None or raw_df.empty:
        return pd.DataFrame()
    df = raw_df.copy()
    time_col = "day" if "day" in df.columns else df.columns[0]
    df["datetime"] = pd.to_datetime(df[time_col], errors="coerce")
    df = df[df["datetime"].dt.strftime("%Y-%m-%d") == target_date_str].copy()
    if df.empty:
        return pd.DataFrame()

    out = pd.DataFrame(
        {
            "symbol": symbol,
            "datetime": df["datetime"],
            "open": to_numeric_safe(df["open"]),
            "high": to_numeric_safe(df["high"]),
            "low": to_numeric_safe(df["low"]),
            "close": to_numeric_safe(df["close"]),
            "volume": to_numeric_safe(df["volume"]),
            "amount": to_numeric_safe(df["amount"]) if "amount" in df.columns else float("nan"),
        }
    )
    return out.sort_values("datetime").reset_index(drop=True)


def _clean_em_min_df(
    raw_df: pd.DataFrame, *, symbol: str, target_date_str: str
) -> pd.DataFrame:
    """清洗东财分钟线并切片出目标交易日数据。"""
    if raw_df is None or raw_df.empty:
        return pd.DataFrame()
    df = raw_df.copy()
    df["datetime"] = pd.to_datetime(df["时间"], errors="coerce")
    df = df[df["datetime"].dt.strftime("%Y-%m-%d") == target_date_str].copy()
    if df.empty:
        return pd.DataFrame()

    out = pd.DataFrame(
        {
            "symbol": symbol,
            "datetime": df["datetime"],
            "open": to_numeric_safe(df["开盘"]),
            "high": to_numeric_safe(df["最高"]),
            "low": to_numeric_safe(df["最低"]),
            "close": to_numeric_safe(df["收盘"]),
            "volume": to_numeric_safe(df["成交量"]),
            "amount": to_numeric_safe(df["成交额"]) if "成交额" in df.columns else float("nan"),
        }
    )
    return out.sort_values("datetime").reset_index(drop=True)


def _fetch_single_intraday(
    *,
    symbol: str,
    asset_type: str,
    target_date_str: str,
    period: str,
    source: str,
    em_circuit_open: bool,
    max_retries: int,
    backoff_sec: float,
    logger: logging.Logger,
) -> tuple[pd.DataFrame, bool]:
    """拉取单只股票或指数的目标日期分钟线。返回 (DataFrame, em_circuit_open)。"""
    if symbol.startswith("ths"):
        try:
            d_ths, _, df_ths = fetch_ths_micro_intraday_df(symbol)
            if d_ths == target_date_str and not df_ths.empty:
                return df_ths, em_circuit_open
        except Exception as exc:
            logger.warning("同花顺指数 %s 分时抓取失败: %s", symbol, exc)
        return pd.DataFrame(), em_circuit_open

    if source == "em_with_sina_fallback" and not em_circuit_open:
        code6 = normalize_code(symbol)
        start_dt = f"{target_date_str} 09:00:00"
        end_dt = f"{target_date_str} 15:05:00"
        try:
            if asset_type == "index":
                raw = call_with_retry(
                    lambda: ak.index_zh_hist_min_em(
                        symbol=code6,
                        period=period,
                        start_date=start_dt,
                        end_date=end_dt,
                    ),
                    max_retries=1,
                    backoff_sec=backoff_sec,
                    logger=logger,
                    label=f"index_zh_hist_min_em({symbol})",
                )
            else:
                raw = call_with_retry(
                    lambda: ak.stock_zh_a_hist_min_em(
                        symbol=code6,
                        period=period,
                        adjust="",
                        start_date=start_dt,
                        end_date=end_dt,
                    ),
                    max_retries=1,
                    backoff_sec=backoff_sec,
                    logger=logger,
                    label=f"stock_zh_a_hist_min_em({symbol})",
                )
            return _clean_em_min_df(raw, symbol=symbol, target_date_str=target_date_str), False
        except Exception as exc:
            if "Push2RateLimitError" in type(exc).__name__:
                logger.warning("东财 push2 触发限流，本次任务后续全部自动降级至新浪分时接口")
                em_circuit_open = True
            else:
                logger.warning("东财分时 %s 失败 (%s)，降级至新浪接口", symbol, exc)

    raw = call_with_retry(
        lambda: ak.stock_zh_a_hist_min_sina(symbol=symbol, period=period),
        max_retries=max_retries,
        backoff_sec=backoff_sec,
        logger=logger,
        label=f"stock_zh_a_hist_min_sina({symbol})",
    )
    return _clean_sina_min_df(raw, symbol=symbol, target_date_str=target_date_str), em_circuit_open


def _load_existing_merged_symbols(merged_path: Path) -> set[str]:
    """从单日合并分时 Parquet 中读取已完成抓取的标的集合。"""
    if not merged_path.exists():
        return set()
    try:
        df = pd.read_parquet(merged_path, columns=["symbol"])
        return set(df["symbol"].dropna().astype(str).unique().tolist())
    except Exception:
        return set()


def _merge_and_cleanup(
    *,
    new_frames: list[pd.DataFrame],
    shard_dir: Path,
    output_path: Path,
    force: bool,
    cleanup_shards: bool,
) -> Path | None:
    """将新抓数据（及可能残存的碎片文件）与既有合并表整合去重，并清理碎片目录。"""
    frames: list[pd.DataFrame] = []
    if not force and output_path.exists():
        existing = pd.read_parquet(output_path)
        if not existing.empty:
            frames.append(existing)

    if shard_dir.exists():
        for f in sorted(shard_dir.glob("*.parquet")):
            d = pd.read_parquet(f)
            if not d.empty:
                frames.append(d)

    for d in new_frames:
        if not d.empty:
            frames.append(d)

    if not frames:
        if cleanup_shards and shard_dir.exists():
            shutil.rmtree(shard_dir, ignore_errors=True)
        return output_path if output_path.exists() else None

    merged = pd.concat(frames, ignore_index=True)
    merged["datetime"] = pd.to_datetime(merged["datetime"])
    merged = (
        merged.drop_duplicates(subset=["symbol", "datetime"], keep="last")
        .sort_values(["symbol", "datetime"])
        .reset_index(drop=True)
    )
    save_dataframe(merged, output_path, export_csv=False)

    if cleanup_shards and shard_dir.exists():
        shutil.rmtree(shard_dir, ignore_errors=True)
    return output_path


def run_stage2_intraday(
    target_date: dt.date,
    *,
    config: dict[str, Any] | None = None,
    force: bool = False,
    limit: int | None = None,
    logger: logging.Logger,
) -> Stage2Result:
    """执行阶段二：按阶段一生成的 target_manifest 局部拉取 1 分钟分时并直接合并落盘。"""
    cfg = config or load_collector_config()
    col_cfg = cfg.get("collector", {})

    period = str(col_cfg.get("intraday_period", "1"))
    source = str(col_cfg.get("intraday_source", "sina"))
    interval = float(col_cfg.get("request_interval_sec", 0.35))
    max_retries = int(col_cfg.get("max_retries", 3))
    backoff_sec = float(col_cfg.get("retry_backoff_sec", 2.0))
    cleanup_shards = bool(col_cfg.get("cleanup_shards_after_merge", True))

    date_dash = target_date.strftime("%Y-%m-%d")
    intraday_dir = DAILY_INTRADAY_DIR / date_dash
    manifest_path = intraday_dir / "target_manifest.parquet"
    if not manifest_path.exists():
        raise FileNotFoundError(
            f"未找到阶段一生成的目标清单: {manifest_path}，请先运行阶段一"
        )

    manifest = pd.read_parquet(manifest_path)
    indices_df = manifest[manifest["asset_type"] == "index"].copy()
    stocks_df = manifest[manifest["asset_type"] == "stock"].copy()
    if limit is not None and limit >= 0:
        stocks_df = stocks_df.head(limit)
        logger.info("调试模式启用 --limit=%d，本次股票分时最多抓取 %d 只", limit, len(stocks_df))

    work_df = pd.concat([indices_df, stocks_df], ignore_index=True)

    stocks_merged_path = intraday_dir / f"all_stocks_{period}m.parquet"
    indices_merged_path = intraday_dir / f"all_indices_{period}m.parquet"
    stocks_shard_dir = intraday_dir / ("stocks" if period == "1" else f"stocks_{period}m")
    indices_shard_dir = intraday_dir / ("indices" if period == "1" else f"indices_{period}m")

    cached_stocks = set() if force else _load_existing_merged_symbols(stocks_merged_path)
    cached_indices = set() if force else _load_existing_merged_symbols(indices_merged_path)

    logger.info(
        "=== [阶段二] 开始按需抓取 %s %s分钟分时（共 %d 个目标：指数 %d + 股票 %d）===",
        date_dash,
        period,
        len(work_df),
        len(indices_df),
        len(stocks_df),
    )

    fetched_ok = 0
    skipped_cached = 0
    empty_or_missing = 0
    failed = 0
    em_circuit_open = False
    new_stock_frames: list[pd.DataFrame] = []
    new_index_frames: list[pd.DataFrame] = []

    total = len(work_df)
    for idx, row in work_df.iterrows():
        symbol = str(row["symbol"])
        name = str(row.get("name", "") or "")
        asset_type = str(row["asset_type"])

        cached_set = cached_indices if asset_type == "index" else cached_stocks
        shard_file = (indices_shard_dir if asset_type == "index" else stocks_shard_dir) / f"{symbol}.parquet"
        if not force and (symbol in cached_set or shard_file.exists()):
            skipped_cached += 1
            continue

        try:
            df, em_circuit_open = _fetch_single_intraday(
                symbol=symbol,
                asset_type=asset_type,
                target_date_str=date_dash,
                period=period,
                source=source,
                em_circuit_open=em_circuit_open,
                max_retries=max_retries,
                backoff_sec=backoff_sec,
                logger=logger,
            )
            if df.empty:
                empty_or_missing += 1
            else:
                if asset_type == "index":
                    new_index_frames.append(df)
                else:
                    new_stock_frames.append(df)
                fetched_ok += 1
        except Exception as exc:
            failed += 1
            logger.warning("抓取 %s (%s) 分时失败: %s", symbol, name, exc)

        done_n = idx + 1
        if done_n % 20 == 0 or done_n == total:
            logger.info(
                "分时抓取进度: %d/%d | 成功=%d 缓存=%d 空数据=%d 失败=%d",
                done_n,
                total,
                fetched_ok,
                skipped_cached,
                empty_or_missing,
                failed,
            )

        if interval > 0 and done_n < total:
            time.sleep(interval)

    stocks_merged = _merge_and_cleanup(
        new_frames=new_stock_frames,
        shard_dir=stocks_shard_dir,
        output_path=stocks_merged_path,
        force=force,
        cleanup_shards=cleanup_shards,
    )
    indices_merged = _merge_and_cleanup(
        new_frames=new_index_frames,
        shard_dir=indices_shard_dir,
        output_path=indices_merged_path,
        force=force,
        cleanup_shards=cleanup_shards,
    )

    logger.info(
        "阶段二分时采集结束: 总目标=%d | 新抓取=%d | 命中缓存=%d | 空数据=%d | 失败=%d",
        total,
        fetched_ok,
        skipped_cached,
        empty_or_missing,
        failed,
    )

    try:
        update_ladder_stock_klines(target_date, force=force, logger=logger)
    except Exception as exc:
        logger.warning("生成连板天梯个股多周期 K 线包失败（不影响分时复盘主流程）: %s", exc)

    return Stage2Result(
        trade_date=date_dash,
        total_targets=total,
        fetched_ok=fetched_ok,
        skipped_cached=skipped_cached,
        empty_or_missing=empty_or_missing,
        failed=failed,
        stocks_merged_path=stocks_merged,
        indices_merged_path=indices_merged,
    )


def run_stage2_intraday_batch(
    trade_dates: list[dt.date],
    *,
    period: str = "1",
    config: dict[str, Any] | None = None,
    force: bool = False,
    logger: logging.Logger,
) -> dict[str, Any]:
    """多日历史回补优化：按标的一次请求新浪多日分钟线，直接按日合并落盘，不留碎片文件。"""
    cfg = config or load_collector_config()
    col_cfg = cfg.get("collector", {})
    interval = float(col_cfg.get("request_interval_sec", 0.35))
    max_retries = int(col_cfg.get("max_retries", 3))
    backoff_sec = float(col_cfg.get("retry_backoff_sec", 2.0))
    cleanup_shards = bool(col_cfg.get("cleanup_shards_after_merge", True))

    stock_subdir = "stocks" if period == "1" else f"stocks_{period}m"
    index_subdir = "indices" if period == "1" else f"indices_{period}m"

    symbol_dates: dict[tuple[str, str], set[str]] = {}
    date_strs: list[str] = []
    for d in sorted(trade_dates):
        ds = d.strftime("%Y-%m-%d")
        date_strs.append(ds)
        day_dir = DAILY_INTRADAY_DIR / ds
        manifest_path = day_dir / "target_manifest.parquet"
        if not manifest_path.exists():
            continue
        cached_s = set() if force else _load_existing_merged_symbols(day_dir / f"all_stocks_{period}m.parquet")
        cached_i = set() if force else _load_existing_merged_symbols(day_dir / f"all_indices_{period}m.parquet")
        mf = pd.read_parquet(manifest_path)
        for _, row in mf.iterrows():
            sym = str(row["symbol"])
            atype = str(row["asset_type"])
            cached = cached_i if atype == "index" else cached_s
            if not force and sym in cached:
                continue
            symbol_dates.setdefault((sym, atype), set()).add(ds)

    unique_targets = sorted(symbol_dates.keys(), key=lambda x: (0 if x[1] == "index" else 1, x[0]))
    total = len(unique_targets)
    logger.info(
        "=== [批量阶段二] %s分钟分时去重回补 | 日期数=%d (%s ~ %s) | 待拉取唯一标的=%d ===",
        period,
        len(date_strs),
        date_strs[0] if date_strs else "",
        date_strs[-1] if date_strs else "",
        total,
    )

    fetched_symbols = 0
    failed_symbols = 0
    empty_day_files = 0
    day_new_stocks: dict[str, list[pd.DataFrame]] = {ds: [] for ds in date_strs}
    day_new_indices: dict[str, list[pd.DataFrame]] = {ds: [] for ds in date_strs}

    for i, (sym, atype) in enumerate(unique_targets, start=1):
        need_dates = symbol_dates[(sym, atype)]
        try:
            raw = call_with_retry(
                lambda s=sym: ak.stock_zh_a_hist_min_sina(symbol=s, period=period),
                max_retries=max_retries,
                backoff_sec=backoff_sec,
                logger=logger,
                label=f"sina_min{period}({sym})",
            )
            if raw is None or raw.empty:
                empty_day_files += len(need_dates)
            else:
                df = raw.copy()
                time_col = "day" if "day" in df.columns else df.columns[0]
                df["datetime"] = pd.to_datetime(df[time_col], errors="coerce")
                df["date_str"] = df["datetime"].dt.strftime("%Y-%m-%d")
                df["open"] = to_numeric_safe(df["open"])
                df["high"] = to_numeric_safe(df["high"])
                df["low"] = to_numeric_safe(df["low"])
                df["close"] = to_numeric_safe(df["close"])
                df["volume"] = to_numeric_safe(df["volume"])
                df["amount"] = (
                    to_numeric_safe(df["amount"]) if "amount" in df.columns else float("nan")
                )

                for ds in sorted(need_dates):
                    part = df[df["date_str"] == ds]
                    if part.empty:
                        empty_day_files += 1
                        continue
                    out = part[["datetime", "open", "high", "low", "close", "volume", "amount"]].copy()
                    out.insert(0, "symbol", sym)
                    out = out.sort_values("datetime").reset_index(drop=True)
                    if atype == "index":
                        day_new_indices[ds].append(out)
                    else:
                        day_new_stocks[ds].append(out)
            fetched_symbols += 1
        except Exception as exc:
            failed_symbols += 1
            logger.warning("批量拉取 %s (%s分钟) 失败: %s", sym, period, exc)

        if i % 30 == 0 or i == total:
            logger.info(
                "批量%s分钟进度: %d/%d 标的 | 窗口外/空=%d | 失败标的=%d",
                period,
                i,
                total,
                empty_day_files,
                failed_symbols,
            )

        if interval > 0 and i < total:
            time.sleep(interval)

    merged_days = 0
    for ds in date_strs:
        day_dir = DAILY_INTRADAY_DIR / ds
        s_m = _merge_and_cleanup(
            new_frames=day_new_stocks[ds],
            shard_dir=day_dir / stock_subdir,
            output_path=day_dir / f"all_stocks_{period}m.parquet",
            force=force,
            cleanup_shards=cleanup_shards,
        )
        i_m = _merge_and_cleanup(
            new_frames=day_new_indices[ds],
            shard_dir=day_dir / index_subdir,
            output_path=day_dir / f"all_indices_{period}m.parquet",
            force=force,
            cleanup_shards=cleanup_shards,
        )
        if s_m or i_m:
            merged_days += 1

    logger.info(
        "批量%s分钟回补完成: 拉取标的=%d | 失败=%d | 合并完成天数=%d",
        period,
        fetched_symbols,
        failed_symbols,
        merged_days,
    )
    return {
        "period": period,
        "unique_targets": total,
        "fetched_symbols": fetched_symbols,
        "failed_symbols": failed_symbols,
        "empty_day_files": empty_day_files,
        "merged_days": merged_days,
    }
