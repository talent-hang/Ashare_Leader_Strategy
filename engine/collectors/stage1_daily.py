"""阶段一采集器主控入口：每日短线生态粗筛 + 题材聚合 + 分时目标清单生成。"""

from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import akshare as ak
import pandas as pd

from ..paths import DAILY_BOARDS_DIR, DAILY_CACHE_DIR, DAILY_INTRADAY_DIR, DAILY_THEMES_DIR
from .calendar import get_latest_trade_date, get_prev_trade_date
from .market_indices import fetch_indices_daily, update_indices_kline_bundle
from .market_stats import (
    build_target_manifest,
    compute_and_append_market_stats,
    summarize_hot_industries,
)
from .taxonomy import (
    enrich_pool_with_taxonomy,
    ensure_stock_taxonomy,
    extract_snapshot_from_pools,
    fetch_ths_concept_flow_and_meta,
    inject_virtual_themes_to_pool,
    load_concept_meta_map,
    load_stock_hot_snapshot,
    save_stock_hot_snapshot,
    summarize_hot_concepts,
    summarize_hot_sw3_industries,
)
from .utils import (
    NetworkOfflineError,
    call_with_retry,
    check_network_connectivity,
    load_collector_config,
    normalize_code,
    save_dataframe,
    setup_logger,
    to_prefixed_symbol,
)


@dataclass
class Stage1Result:
    trade_date: str
    is_latest_trade_day: bool
    zt_count: int
    zb_count: int
    dt_count: int
    prev_zt_count: int
    lhb_count: int
    hot_industries: list[str]
    hot_concepts: list[str]
    target_stock_count: int
    target_index_count: int
    manifest_path: Path
    daily_stats: dict[str, Any]


def _safe_fetch_pool(
    fn,
    *,
    label: str,
    max_retries: int,
    backoff_sec: float,
    logger: logging.Logger,
) -> pd.DataFrame:
    """安全拉取单个涨跌停/龙虎榜池；接口无数据时返回空表。"""
    try:
        df = call_with_retry(
            fn,
            max_retries=max_retries,
            backoff_sec=backoff_sec,
            logger=logger,
            label=label,
        )
        return df.copy() if df is not None else pd.DataFrame()
    except Exception as exc:
        logger.warning("%s 拉取失败，返回空表 (%s: %s)", label, type(exc).__name__, exc)
        return pd.DataFrame()


def _standardize_pool_codes(df: pd.DataFrame, code_col: str = "代码") -> pd.DataFrame:
    if df.empty or code_col not in df.columns:
        return df
    out = df.copy()
    out["code"] = out[code_col].map(normalize_code)
    out["symbol"] = out["code"].map(to_prefixed_symbol)
    return out.drop_duplicates(subset=["code"]).reset_index(drop=True)


def _drop_suspended_pool_rows(
    df: pd.DataFrame,
    *,
    label: str,
    logger: logging.Logger,
) -> pd.DataFrame:
    """剔除停牌或无有效成交的占位行（如东财涨停/昨涨停池中 涨跌幅=-100% 且成交额=0 的停牌标的）。"""
    if df.empty:
        return df
    mask_drop = pd.Series(False, index=df.index)
    if "成交额" in df.columns:
        amt = pd.to_numeric(df["成交额"], errors="coerce").fillna(0.0)
        mask_drop = mask_drop | (amt <= 0.0)
    if "涨跌幅" in df.columns:
        pct = pd.to_numeric(df["涨跌幅"], errors="coerce")
        mask_drop = mask_drop | (pct <= -90.0)
    if mask_drop.any():
        dropped = df.loc[mask_drop, "名称"].astype(str).tolist() if "名称" in df.columns else []
        logger.info("已从 %s 剔除 %d 只停牌/无成交标的: %s", label, int(mask_drop.sum()), dropped)
        return df.loc[~mask_drop].reset_index(drop=True)
    return df


def _load_or_fetch(
    parquet_path: Path,
    *,
    force: bool,
    fetch_fn,
    label: str,
    max_retries: int,
    backoff_sec: float,
    logger: logging.Logger,
    standardize: bool = True,
    require_columns: tuple[str, ...] = (),
) -> tuple[pd.DataFrame, bool]:
    """命中当日真实缓存且结构完整时跳过网络抓取，否则拉取。"""
    if not force and parquet_path.exists():
        try:
            df_cached = pd.read_parquet(parquet_path)
            if not df_cached.empty and all(c in df_cached.columns for c in require_columns):
                logger.info("命中阶段一缓存，跳过网络抓取: %s (%d 条)", label, len(df_cached))
                return df_cached, True
        except Exception:
            pass
    df = _safe_fetch_pool(
        fetch_fn, label=label, max_retries=max_retries, backoff_sec=backoff_sec, logger=logger
    )
    if standardize:
        df = _standardize_pool_codes(df)
    return df, False


def run_stage1_daily(
    target_date: dt.date,
    *,
    config: dict[str, Any] | None = None,
    force: bool = False,
    logger: logging.Logger | None = None,
) -> Stage1Result:
    """执行指定交易日的阶段一采集、精细题材聚合与分时目标清单生成。"""
    cfg = config or load_collector_config()
    col_cfg = cfg.get("collector", {})
    tax_cfg = cfg.get("taxonomy", {})
    concept_cfg = cfg.get("hot_concept", {})
    hot_cfg = cfg.get("hot_sector", {})
    pool_cfg = cfg.get("target_pool", {})
    indices_cfg = cfg.get("indices", [])

    max_retries = int(col_cfg.get("max_retries", 3))
    backoff_sec = float(col_cfg.get("retry_backoff_sec", 2.0))
    export_csv = bool(col_cfg.get("export_csv", False))

    date_ymd = target_date.strftime("%Y%m%d")
    date_dash = target_date.strftime("%Y-%m-%d")
    logger = logger or setup_logger("stage1_daily", date_dash)

    latest_td = get_latest_trade_date(logger=logger)
    is_latest = target_date == latest_td
    prev_td = get_prev_trade_date(target_date, logger=logger)
    prev_ymd = prev_td.strftime("%Y%m%d") if prev_td else date_ymd

    boards_dir = DAILY_BOARDS_DIR / date_dash
    themes_dir = DAILY_THEMES_DIR / date_dash
    cache_dir = DAILY_CACHE_DIR / date_dash
    boards_dir.mkdir(parents=True, exist_ok=True)
    themes_dir.mkdir(parents=True, exist_ok=True)
    cache_dir.mkdir(parents=True, exist_ok=True)

    logger.info("========== 阶段一采集开始 | 日期=%s | 是否最新交易日=%s ==========", date_dash, is_latest)

    def _check_online_before_fetch() -> None:
        if not check_network_connectivity():
            msg = "未检测到可用网络连接（东财/腾讯行情主机不可达），终止抓取以防覆盖本地数据。"
            logger.error(msg)
            raise NetworkOfflineError(msg)

    zt_path = boards_dir / "zt_pool.parquet"
    prev_zt_path = boards_dir / "prev_zt_pool.parquet"
    zb_path = boards_dir / "zb_pool.parquet"
    dt_path = boards_dir / "dt_pool.parquet"
    lhb_path = themes_dir / "lhb_detail.parquet"
    idx_daily_path = boards_dir / "indices_daily.parquet"

    need_network = (
        force
        or not zt_path.exists()
        or not zb_path.exists()
        or not dt_path.exists()
        or not prev_zt_path.exists()
        or not idx_daily_path.exists()
    )
    if need_network:
        _check_online_before_fetch()

    zt_df, _ = _load_or_fetch(
        zt_path,
        force=force,
        fetch_fn=lambda: ak.stock_zt_pool_em(date=date_ymd),
        label=f"stock_zt_pool_em({date_ymd})",
        max_retries=max_retries,
        backoff_sec=backoff_sec,
        logger=logger,
        require_columns=("code", "封板资金"),
    )
    prev_zt_df, _ = _load_or_fetch(
        prev_zt_path,
        force=force,
        fetch_fn=lambda: ak.stock_zt_pool_previous_em(date=date_ymd),
        label=f"stock_zt_pool_previous_em({date_ymd})",
        max_retries=max_retries,
        backoff_sec=backoff_sec,
        logger=logger,
    )
    zb_df, _ = _load_or_fetch(
        zb_path,
        force=force,
        fetch_fn=lambda: ak.stock_zt_pool_zbgc_em(date=date_ymd),
        label=f"stock_zt_pool_zbgc_em({date_ymd})",
        max_retries=max_retries,
        backoff_sec=backoff_sec,
        logger=logger,
    )
    dt_df, _ = _load_or_fetch(
        dt_path,
        force=force,
        fetch_fn=lambda: ak.stock_zt_pool_dtgc_em(date=date_ymd),
        label=f"stock_zt_pool_dtgc_em({date_ymd})",
        max_retries=max_retries,
        backoff_sec=backoff_sec,
        logger=logger,
    )

    zt_df = _drop_suspended_pool_rows(zt_df, label="zt_pool", logger=logger)
    prev_zt_df = _drop_suspended_pool_rows(prev_zt_df, label="prev_zt_pool", logger=logger)
    zb_df = _drop_suspended_pool_rows(zb_df, label="zb_pool", logger=logger)
    dt_df = _drop_suspended_pool_rows(dt_df, label="dt_pool", logger=logger)

    logger.info(
        "涨跌停生态读取完成: 涨停=%d | 昨涨停=%d | 炸板=%d | 跌停=%d",
        len(zt_df), len(prev_zt_df), len(zb_df), len(dt_df),
    )

    all_pool_codes: list[str] = []
    for sub in (zt_df, prev_zt_df, zb_df, dt_df):
        if not sub.empty and "code" in sub.columns:
            all_pool_codes.extend(sub["code"].tolist())
    norm_pool_codes = sorted({normalize_code(c) for c in all_pool_codes if normalize_code(c).isdigit()})

    hot_snapshot_path = themes_dir / "stock_hot_snapshot.parquet"
    if norm_pool_codes:
        tax_df = pd.DataFrame()
        if is_latest:
            tax_df = ensure_stock_taxonomy(
                norm_pool_codes,
                fetch_hot_kw=bool(tax_cfg.get("fetch_hot_keywords_on_latest", True)),
                cache_ttl_days=int(tax_cfg.get("cache_ttl_days", 90)),
                request_interval_sec=float(tax_cfg.get("request_interval_sec", 0.08)),
                logger=logger,
            )
            save_stock_hot_snapshot(hot_snapshot_path, tax_df, date_dash)
        else:
            # 历史交易日回放严禁混入今日最新热词：优先读当日热词快照；若尚未单独落盘，先从已有池文件中固化提取
            snap_df = load_stock_hot_snapshot(hot_snapshot_path) if not force else pd.DataFrame()
            if snap_df.empty:
                snap_df = extract_snapshot_from_pools([zt_df, prev_zt_df, zb_df, dt_df], date_dash)
                if not snap_df.empty:
                    save_stock_hot_snapshot(hot_snapshot_path, snap_df, date_dash)
                    logger.info("已从历史池固化当日热词快照（防前视偏差）: %s (%d 条)", hot_snapshot_path, len(snap_df))

            snap_codes = set(snap_df["code"].tolist()) if (not snap_df.empty and "code" in snap_df.columns) else set()
            missing_codes = [c for c in norm_pool_codes if c not in snap_codes]
            if missing_codes:
                static_df = ensure_stock_taxonomy(
                    missing_codes,
                    fetch_hot_kw=False,
                    cache_ttl_days=int(tax_cfg.get("cache_ttl_days", 90)),
                    request_interval_sec=float(tax_cfg.get("request_interval_sec", 0.08)),
                    logger=logger,
                )
                if not static_df.empty:
                    static_df = static_df.copy()
                    # 历史补缺只用静态 F10 概念与申万行业，清空全局最新热词防前视污染
                    static_df["hot_concepts"] = ""
                    static_df["top_hot_concept"] = ""
                    tax_df = pd.concat([snap_df, static_df], ignore_index=True) if not snap_df.empty else static_df
                else:
                    tax_df = snap_df
            else:
                tax_df = snap_df
            if not tax_df.empty and not hot_snapshot_path.exists():
                save_stock_hot_snapshot(hot_snapshot_path, tax_df, date_dash)

        if not tax_df.empty:
            zt_df = enrich_pool_with_taxonomy(zt_df, tax_df)
            prev_zt_df = enrich_pool_with_taxonomy(prev_zt_df, tax_df)
            zb_df = enrich_pool_with_taxonomy(zb_df, tax_df)
            dt_df = enrich_pool_with_taxonomy(dt_df, tax_df)
            for _df in (zt_df, prev_zt_df, zb_df, dt_df):
                if not _df.empty and "所属行业" in _df.columns and "sw2" in _df.columns:
                    _empty_ind = _df["所属行业"].fillna("").astype(str).str.strip() == ""
                    if _empty_ind.any():
                        _df.loc[_empty_ind, "所属行业"] = _df.loc[_empty_ind, "sw2"].fillna("").astype(str)

    zt_df = inject_virtual_themes_to_pool(zt_df)
    prev_zt_df = inject_virtual_themes_to_pool(prev_zt_df)
    zb_df = inject_virtual_themes_to_pool(zb_df)
    dt_df = inject_virtual_themes_to_pool(dt_df)

    save_dataframe(zt_df, zt_path, export_csv=export_csv)
    save_dataframe(prev_zt_df, prev_zt_path, export_csv=export_csv)
    save_dataframe(zb_df, zb_path, export_csv=export_csv)
    save_dataframe(dt_df, dt_path, export_csv=export_csv)

    if not force and lhb_path.exists():
        lhb_df = pd.read_parquet(lhb_path)
    else:
        lhb_df = _safe_fetch_pool(
            lambda: ak.stock_lhb_detail_em(start_date=prev_ymd, end_date=date_ymd),
            label=f"stock_lhb_detail_em({prev_ymd}~{date_ymd})",
            max_retries=max_retries,
            backoff_sec=backoff_sec,
            logger=logger,
        )
        if not lhb_df.empty and "上榜日" in lhb_df.columns:
            lhb_df = lhb_df[lhb_df["上榜日"].astype(str) == date_dash].copy()
        lhb_df = _standardize_pool_codes(lhb_df)
    save_dataframe(lhb_df, lhb_path, export_csv=export_csv)

    expected_idx_syms = {str(item.get("symbol", "")).strip() for item in indices_cfg if item.get("symbol")}
    if not force and idx_daily_path.exists():
        try:
            indices_df = pd.read_parquet(idx_daily_path)
            have_syms = (
                set(indices_df["symbol"].astype(str))
                if (not indices_df.empty and "symbol" in indices_df.columns)
                else set()
            )
            if indices_df.empty or not expected_idx_syms.issubset(have_syms):
                indices_df = pd.DataFrame()
        except Exception:
            indices_df = pd.DataFrame()
    else:
        indices_df = pd.DataFrame()

    if indices_df.empty:
        _check_online_before_fetch()
        indices_df = fetch_indices_daily(
            indices_cfg,
            target_date,
            is_latest=is_latest,
            max_retries=max_retries,
            backoff_sec=backoff_sec,
            logger=logger,
        )
        if not indices_df.empty:
            save_dataframe(indices_df, idx_daily_path, export_csv=export_csv)

    if is_latest:
        try:
            update_indices_kline_bundle(indices_cfg, end_date=target_date, logger=logger)
        except Exception as exc:
            logger.warning("更新多周期指数 K 线包失败（不影响日内复盘流程）: %s", exc)

    ths_df = pd.DataFrame()
    ths_concept_flow_df = pd.DataFrame()
    spot_df = pd.DataFrame()

    ths_path = themes_dir / "ths_industry_flow.parquet"
    if not force and ths_path.exists():
        ths_df = pd.read_parquet(ths_path)
    elif is_latest:
        ths_df = _safe_fetch_pool(
            lambda: ak.stock_fund_flow_industry_ths(symbol="即时"),
            label="stock_fund_flow_industry_ths",
            max_retries=max_retries,
            backoff_sec=backoff_sec,
            logger=logger,
        )
        if not ths_df.empty:
            save_dataframe(ths_df, ths_path, export_csv=export_csv)

    ths_concept_path = themes_dir / "ths_concept_flow.parquet"
    if not force and ths_concept_path.exists():
        ths_concept_flow_df = pd.read_parquet(ths_concept_path)
    elif is_latest:
        try:
            ths_concept_flow_df = fetch_ths_concept_flow_and_meta(
                max_retries=max_retries, backoff_sec=backoff_sec, logger=logger
            )
            if not ths_concept_flow_df.empty:
                save_dataframe(ths_concept_flow_df, ths_concept_path, export_csv=export_csv)
        except Exception as exc:
            logger.warning("同花顺概念即时流拉取失败，继续使用本地缓存元数据: %s", exc)

    spot_cache_path = cache_dir / "spot_a_sina.parquet"
    if spot_cache_path.exists() and not force:
        spot_df = pd.read_parquet(spot_cache_path)
    elif is_latest:
        spot_df = _safe_fetch_pool(
            ak.stock_zh_a_spot_sina,
            label="stock_zh_a_spot_sina",
            max_retries=max_retries,
            backoff_sec=backoff_sec,
            logger=logger,
        )
        if not spot_df.empty:
            save_dataframe(spot_df, spot_cache_path, export_csv=False)
            logger.info("已缓存当日全市场收盘快照: %s (%d 条)", spot_cache_path, len(spot_df))

    concept_meta_map = load_concept_meta_map()
    hot_concepts_df, hot_concepts = summarize_hot_concepts(
        zt_df=zt_df,
        zb_df=zb_df,
        dt_df=dt_df,
        prev_zt_df=prev_zt_df,
        concept_meta_map=concept_meta_map,
        ths_concept_flow_df=ths_concept_flow_df,
        concept_cfg=concept_cfg,
    )
    save_dataframe(hot_concepts_df, themes_dir / "hot_concepts.parquet", export_csv=export_csv)

    hot_sw3_df = summarize_hot_sw3_industries(zt_df, zb_df, dt_df)
    if not hot_sw3_df.empty:
        save_dataframe(hot_sw3_df, themes_dir / "hot_sw3_industries.parquet", export_csv=export_csv)

    hot_df, hot_industries = summarize_hot_industries(zt_df, zb_df, prev_zt_df, ths_df, hot_cfg)
    save_dataframe(hot_df, themes_dir / "hot_industries.parquet", export_csv=export_csv)

    logger.info(
        "精细概念主线 Top: %s | 申万三级热门: %s | 热点行业: %s",
        hot_concepts[:6],
        hot_sw3_df["sw3"].head(4).tolist() if not hot_sw3_df.empty else [],
        hot_industries[:5],
    )

    manifest_df = build_target_manifest(
        trade_date_str=date_dash,
        zt_df=zt_df,
        zb_df=zb_df,
        dt_df=dt_df,
        prev_zt_df=prev_zt_df,
        lhb_df=lhb_df,
        spot_df=spot_df,
        hot_industries=hot_industries,
        hot_concepts=hot_concepts,
        indices_cfg=indices_cfg,
        pool_cfg=pool_cfg,
    )
    # 阶段二从 intraday/<date>/target_manifest.parquet 读取目标清单
    manifest_path = DAILY_INTRADAY_DIR / date_dash / "target_manifest.parquet"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    save_dataframe(manifest_df, manifest_path, export_csv=export_csv)

    stock_cnt = int((manifest_df["asset_type"] == "stock").sum())
    index_cnt = int((manifest_df["asset_type"] == "index").sum())
    logger.info("阶段二分时目标清单已生成: 股票 %d 只 + 指数 %d 个 -> %s", stock_cnt, index_cnt, manifest_path)

    daily_stats = compute_and_append_market_stats(
        trade_date_str=date_dash,
        zt_df=zt_df,
        zb_df=zb_df,
        dt_df=dt_df,
        prev_zt_df=prev_zt_df,
        indices_df=indices_df,
        spot_df=spot_df,
        hot_industries=hot_industries,
        hot_concepts=hot_concepts,
        export_csv=export_csv,
    )
    logger.info(
        "每日情绪序列已更新: 连板高度=%d | 炸板率=%.2f%% | 昨涨停均溢价=%s | 一进二晋级率=%s",
        daily_stats["max_lb"],
        daily_stats["zb_rate_pct"],
        f"{daily_stats['prev_zt_avg_pct']}%" if daily_stats["prev_zt_avg_pct"] is not None else "N/A",
        f"{daily_stats['promo_rate_1to2_pct']}%" if daily_stats["promo_rate_1to2_pct"] is not None else "N/A",
    )

    return Stage1Result(
        trade_date=date_dash,
        is_latest_trade_day=is_latest,
        zt_count=len(zt_df),
        zb_count=len(zb_df),
        dt_count=len(dt_df),
        prev_zt_count=len(prev_zt_df),
        lhb_count=len(lhb_df),
        hot_industries=hot_industries,
        hot_concepts=hot_concepts,
        target_stock_count=stock_cnt,
        target_index_count=index_cnt,
        manifest_path=manifest_path,
        daily_stats=daily_stats,
    )
