"""阶段一派生汇总模块：热点行业统计、阶段二分时目标清单构建、每日情绪指标序列落盘。"""

from __future__ import annotations

from typing import Any

import pandas as pd

from ..paths import MARKET_STATS_PATH
from .utils import is_elastic_board, normalize_code, save_dataframe, to_numeric_safe, to_prefixed_symbol


def summarize_hot_industries(
    zt_df: pd.DataFrame,
    zb_df: pd.DataFrame,
    prev_zt_df: pd.DataFrame,
    ths_df: pd.DataFrame,
    hot_cfg: dict[str, Any],
) -> tuple[pd.DataFrame, list[str]]:
    """按行业聚合当日涨停家数、最高连板、炸板与昨日首板晋级情况，识别热点行业。"""
    min_zt = int(hot_cfg.get("min_zt_count", 3))
    top_ths_n = int(hot_cfg.get("top_ths_by_pct", 8))
    blacklist = set(hot_cfg.get("blacklist", []) or [])

    records: dict[str, dict[str, Any]] = {}

    if not zt_df.empty and "所属行业" in zt_df.columns:
        zt_work = zt_df.copy()
        zt_work["连板数_num"] = to_numeric_safe(zt_work.get("连板数", pd.Series(dtype=float))).fillna(1)
        zt_work["成交额_num"] = to_numeric_safe(zt_work.get("成交额", pd.Series(dtype=float))).fillna(0)
        for ind, grp in zt_work.groupby("所属行业"):
            ind_name = str(ind).strip()
            if not ind_name or ind_name in blacklist:
                continue
            top_row = grp.sort_values(["连板数_num", "成交额_num"], ascending=[False, False]).iloc[0]
            records[ind_name] = {
                "industry": ind_name,
                "zt_count": int(len(grp)),
                "max_lb": int(grp["连板数_num"].max()),
                "multi_lb_count": int((grp["连板数_num"] >= 2).sum()),
                "zt_amount_yi": round(float(grp["成交额_num"].sum()) / 1e8, 2),
                "leader_sample": str(top_row.get("名称", "")),
                "zb_count": 0,
                "prev_zt_count": 0,
                "ths_pct_chg": None,
                "ths_net_inflow_yi": None,
            }

    if not zb_df.empty and "所属行业" in zb_df.columns:
        for ind, grp in zb_df.groupby("所属行业"):
            ind_name = str(ind).strip()
            if ind_name in records:
                records[ind_name]["zb_count"] = int(len(grp))

    if not prev_zt_df.empty and "所属行业" in prev_zt_df.columns:
        for ind, grp in prev_zt_df.groupby("所属行业"):
            ind_name = str(ind).strip()
            if ind_name in records:
                records[ind_name]["prev_zt_count"] = int(len(grp))

    ths_top_names: set[str] = set()
    if not ths_df.empty and "板块" in ths_df.columns:
        ths_work = ths_df.copy()
        ths_work["涨跌幅_num"] = to_numeric_safe(ths_work.get("涨跌幅", pd.Series(dtype=float)))
        ths_work["净流入_num"] = to_numeric_safe(ths_work.get("净流入", pd.Series(dtype=float)))
        ths_sorted = ths_work.sort_values("涨跌幅_num", ascending=False)
        ths_map = {
            str(r["板块"]).strip(): (r["涨跌幅_num"], r["净流入_num"])
            for _, r in ths_sorted.iterrows()
        }
        for ind_name, rec in records.items():
            if ind_name in ths_map:
                rec["ths_pct_chg"] = (
                    round(float(ths_map[ind_name][0]), 2)
                    if pd.notna(ths_map[ind_name][0])
                    else None
                )
                rec["ths_net_inflow_yi"] = (
                    round(float(ths_map[ind_name][1]), 2)
                    if pd.notna(ths_map[ind_name][1])
                    else None
                )
        for _, r in ths_sorted.head(top_ths_n).iterrows():
            b = str(r["板块"]).strip()
            if b and b not in blacklist:
                ths_top_names.add(b)

    summary_df = pd.DataFrame(records.values())
    if not summary_df.empty:
        summary_df["is_hot_sector"] = (summary_df["zt_count"] >= min_zt) | (
            summary_df["industry"].isin(ths_top_names) & (summary_df["zt_count"] >= 2)
        )
        summary_df = summary_df.sort_values(
            ["zt_count", "max_lb", "zt_amount_yi"], ascending=[False, False, False]
        ).reset_index(drop=True)
        hot_industries = summary_df.loc[summary_df["is_hot_sector"], "industry"].tolist()
    else:
        hot_industries = []

    return summary_df, hot_industries


def _resolve_spot_columns(
    spot_df: pd.DataFrame,
) -> tuple[str | None, str | None, str | None, str | None, float]:
    """兼容腾讯(spot_tx)与新浪(spot_a_sina)全市场收盘快照列名及成交额单位。"""
    cols = set(spot_df.columns) if not spot_df.empty else set()
    code_col = next((c for c in ("code", "dm", "代码") if c in cols), None)
    name_col = next((c for c in ("name", "名称") if c in cols), None)
    zdf_col = next((c for c in ("zdf", "涨跌幅") if c in cols), None)
    if "turnover" in cols:
        return code_col, name_col, zdf_col, "turnover", 1e4  # 万元 -> 亿元
    if "成交额" in cols:
        return code_col, name_col, zdf_col, "成交额", 1e8  # 元 -> 亿元
    return code_col, name_col, zdf_col, None, 1.0


def build_target_manifest(
    *,
    trade_date_str: str,
    zt_df: pd.DataFrame,
    zb_df: pd.DataFrame,
    dt_df: pd.DataFrame,
    prev_zt_df: pd.DataFrame,
    lhb_df: pd.DataFrame,
    spot_df: pd.DataFrame,
    hot_industries: list[str],
    hot_concepts: list[str],
    indices_cfg: list[dict[str, str]],
    pool_cfg: dict[str, Any],
) -> pd.DataFrame:
    """合并去重各路核心标的，构建阶段二按需抓取 1 分钟分时的目标清单。"""
    items: dict[str, dict[str, Any]] = {}
    hot_set = set(hot_industries)
    hot_concept_set = set(hot_concepts[:8])

    def register_stock(
        code_val: Any,
        *,
        name: str = "",
        tag: str,
        priority: int,
        industry: str = "",
        sw3: str = "",
        top_concept: str = "",
        pct_chg: float | None = None,
        amount_yi: float | None = None,
        lb_days: int | None = None,
    ) -> None:
        code = normalize_code(code_val)
        if not code or len(code) != 6 or not code.isdigit():
            return
        symbol = to_prefixed_symbol(code)
        if symbol not in items:
            items[symbol] = {
                "trade_date": trade_date_str,
                "symbol": symbol,
                "code": code,
                "name": name,
                "asset_type": "stock",
                "priority": priority,
                "tags": {tag},
                "industry": industry,
                "sw3": sw3,
                "top_concept": top_concept,
                "pct_chg": pct_chg,
                "amount_yi": amount_yi,
                "lb_days": lb_days,
            }
        else:
            rec = items[symbol]
            rec["tags"].add(tag)
            rec["priority"] = min(rec["priority"], priority)
            if not rec["name"] and name:
                rec["name"] = name
            if not rec["industry"] and industry:
                rec["industry"] = industry
            if not rec["sw3"] and sw3:
                rec["sw3"] = sw3
            if not rec["top_concept"] and top_concept:
                rec["top_concept"] = top_concept
            if rec["pct_chg"] is None and pct_chg is not None:
                rec["pct_chg"] = pct_chg
            if rec["amount_yi"] is None and amount_yi is not None:
                rec["amount_yi"] = amount_yi
            if lb_days is not None and (rec["lb_days"] is None or lb_days > rec["lb_days"]):
                rec["lb_days"] = lb_days

    if pool_cfg.get("include_zt_today", True) and not zt_df.empty:
        for _, r in zt_df.iterrows():
            ind = str(r.get("所属行业", "") or "").strip()
            sw3 = str(r.get("sw3", "") or "").strip() if pd.notna(r.get("sw3")) else ""
            concepts_raw = str(r.get("concepts", "") or "") if pd.notna(r.get("concepts")) else ""
            c_list = [c.strip() for c in concepts_raw.split("|") if c.strip()]
            matched_hot_c = [c for c in c_list if c in hot_concept_set]
            top_c = matched_hot_c[0] if matched_hot_c else (
                str(r.get("top_hot_concept", "") or "") if pd.notna(r.get("top_hot_concept")) else ""
            )
            amt = pd.to_numeric(r.get("成交额"), errors="coerce")
            pct = pd.to_numeric(r.get("涨跌幅"), errors="coerce")
            lb = pd.to_numeric(r.get("连板数"), errors="coerce")
            register_stock(
                r.get("代码", r.get("code")),
                name=str(r.get("名称", "") or ""),
                tag="zt_today",
                priority=1,
                industry=ind,
                sw3=sw3,
                top_concept=top_c,
                pct_chg=round(float(pct), 2) if pd.notna(pct) else None,
                amount_yi=round(float(amt) / 1e8, 2) if pd.notna(amt) else None,
                lb_days=int(lb) if pd.notna(lb) else 1,
            )
            if ind in hot_set:
                register_stock(r.get("代码", r.get("code")), tag="hot_sector", priority=1)
            if matched_hot_c:
                register_stock(r.get("代码", r.get("code")), tag="hot_concept", priority=1)

    for df_pool, flag_key, tag_name, prio in (
        (zb_df, "include_zb_today", "zb_today", 1),
        (dt_df, "include_dt_today", "dt_today", 1),
        (prev_zt_df, "include_prev_zt", "prev_zt", 2),
    ):
        if pool_cfg.get(flag_key, True) and not df_pool.empty:
            for _, r in df_pool.iterrows():
                amt = pd.to_numeric(r.get("成交额"), errors="coerce")
                pct = pd.to_numeric(r.get("涨跌幅"), errors="coerce")
                register_stock(
                    r.get("代码", r.get("code")),
                    name=str(r.get("名称", "") or ""),
                    tag=tag_name,
                    priority=prio,
                    industry=str(r.get("所属行业", "") or "").strip(),
                    pct_chg=round(float(pct), 2) if pd.notna(pct) else None,
                    amount_yi=round(float(amt) / 1e8, 2) if pd.notna(amt) else None,
                )

    spot_code_col, spot_name_col, spot_zdf_col, spot_turn_col, spot_turn_div = _resolve_spot_columns(spot_df)
    if not spot_df.empty and spot_code_col and spot_zdf_col and spot_turn_col:
        sw = spot_df.copy()
        sw["turnover_yi"] = to_numeric_safe(sw[spot_turn_col]).fillna(0.0) / spot_turn_div
        sw["zdf_num"] = to_numeric_safe(sw[spot_zdf_col])
        sw["pure_code"] = sw[spot_code_col].map(normalize_code)

        top_n = int(pool_cfg.get("core_turnover_top_n", 30))
        min_yi = float(pool_cfg.get("core_turnover_min_yi", 20.0))
        min_up = float(pool_cfg.get("core_min_up_pct", 3.0))
        max_down = float(pool_cfg.get("core_max_down_pct", -5.0))
        for _, r in sw.sort_values("turnover_yi", ascending=False).head(top_n).iterrows():
            if r["turnover_yi"] < min_yi or pd.isna(r["zdf_num"]):
                continue
            if r["zdf_num"] >= min_up or r["zdf_num"] <= max_down:
                register_stock(
                    r["pure_code"],
                    name=str(r.get(spot_name_col, "") or "") if spot_name_col else "",
                    tag="core_turnover_up" if r["zdf_num"] >= min_up else "core_turnover_down",
                    priority=3,
                    pct_chg=round(float(r["zdf_num"]), 2),
                    amount_yi=round(float(r["turnover_yi"]), 2),
                )

        elastic_pct = float(pool_cfg.get("elastic_min_pct", 8.0))
        elastic_yi = float(pool_cfg.get("elastic_min_turnover_yi", 3.0))
        elastic_df = sw[
            sw["pure_code"].map(is_elastic_board)
            & (sw["zdf_num"] >= elastic_pct)
            & (sw["turnover_yi"] >= elastic_yi)
        ]
        for _, r in elastic_df.iterrows():
            register_stock(
                r["pure_code"],
                name=str(r.get(spot_name_col, "") or "") if spot_name_col else "",
                tag="elastic_20cm_30cm",
                priority=3,
                pct_chg=round(float(r["zdf_num"]), 2),
                amount_yi=round(float(r["turnover_yi"]), 2),
            )

    if pool_cfg.get("include_lhb", False) and not lhb_df.empty and "代码" in lhb_df.columns:
        for _, r in lhb_df.drop_duplicates(subset=["代码"]).iterrows():
            pct = pd.to_numeric(r.get("涨跌幅"), errors="coerce")
            amt = pd.to_numeric(r.get("市场总成交额"), errors="coerce")
            register_stock(
                r["代码"],
                name=str(r.get("名称", "") or ""),
                tag="lhb",
                priority=4,
                pct_chg=round(float(pct), 2) if pd.notna(pct) else None,
                amount_yi=round(float(amt) / 1e8, 2) if pd.notna(amt) else None,
            )

    stock_rows: list[dict[str, Any]] = []
    for rec in items.values():
        rec["tags"] = "|".join(sorted(rec["tags"]))
        stock_rows.append(rec)

    stock_df = pd.DataFrame(stock_rows)
    max_stocks = int(pool_cfg.get("max_intraday_stocks", 300))
    if not stock_df.empty:
        stock_df["_lb_sort"] = stock_df["lb_days"].fillna(0)
        stock_df["_amt_sort"] = stock_df["amount_yi"].fillna(0)
        stock_df = stock_df.sort_values(
            ["priority", "_lb_sort", "_amt_sort"], ascending=[True, False, False]
        )
        zt_cnt = int(stock_df["tags"].str.contains("zt_today", na=False).sum())
        effective_cap = max(max_stocks, zt_cnt)
        stock_df = (
            stock_df.drop(columns=["_lb_sort", "_amt_sort"])
            .head(effective_cap)
            .reset_index(drop=True)
        )

    index_rows = [
        {
            "trade_date": trade_date_str,
            "symbol": idx["symbol"],
            "code": normalize_code(idx["symbol"]),
            "name": idx["name"],
            "asset_type": "index",
            "priority": 0,
            "tags": "market_index",
            "industry": "大盘指数",
            "sw3": "",
            "top_concept": "",
            "pct_chg": None,
            "amount_yi": None,
            "lb_days": None,
        }
        for idx in indices_cfg
    ]
    return pd.concat([pd.DataFrame(index_rows), stock_df], ignore_index=True)


def compute_and_append_market_stats(
    *,
    trade_date_str: str,
    zt_df: pd.DataFrame,
    zb_df: pd.DataFrame,
    dt_df: pd.DataFrame,
    prev_zt_df: pd.DataFrame,
    indices_df: pd.DataFrame,
    spot_df: pd.DataFrame,
    hot_industries: list[str],
    hot_concepts: list[str],
    export_csv: bool,
) -> dict[str, Any]:
    """计算当日市场情绪核心日指标，并增量更新到 data/daily/daily_market_stats。"""
    zt_count = int(len(zt_df))
    zb_count = int(len(zb_df))
    dt_count = int(len(dt_df))
    prev_zt_count = int(len(prev_zt_df))

    zb_rate = (
        round(zb_count / (zt_count + zb_count) * 100.0, 2)
        if (zt_count + zb_count) > 0
        else 0.0
    )

    max_lb = 0
    multi_lb_count = 0
    if not zt_df.empty and "连板数" in zt_df.columns:
        lb_series = to_numeric_safe(zt_df["连板数"]).fillna(1)
        max_lb = int(lb_series.max())
        multi_lb_count = int((lb_series >= 2).sum())

    prev_zt_avg_pct = None
    prev_zt_first_avg_pct = None
    prev_zt_high_avg_pct = None
    prev_zt_big_loss_count = 0
    prev_zt_severe_loss_count = 0
    promo_rate_all = None
    promo_rate_1to2 = None
    promo_rate_high = None

    if not prev_zt_df.empty:
        prev_pct = to_numeric_safe(prev_zt_df.get("涨跌幅", pd.Series(dtype=float)))
        if prev_pct.notna().any():
            prev_zt_avg_pct = round(float(prev_pct.mean()), 2)
            prev_zt_big_loss_count = int((prev_pct <= -5.0).sum())
            prev_zt_severe_loss_count = int((prev_pct <= -7.0).sum())
            if "昨日连板数" in prev_zt_df.columns:
                prev_lb_num = to_numeric_safe(prev_zt_df["昨日连板数"]).fillna(1)
                first_pct = prev_pct[(prev_lb_num == 1) & prev_pct.notna()]
                high_pct = prev_pct[(prev_lb_num >= 2) & prev_pct.notna()]
                if not first_pct.empty:
                    prev_zt_first_avg_pct = round(float(first_pct.mean()), 2)
                if not high_pct.empty:
                    prev_zt_high_avg_pct = round(float(high_pct.mean()), 2)

        today_zt_codes = (
            set(zt_df["code"].tolist()) if (not zt_df.empty and "code" in zt_df.columns) else set()
        )
        if "code" in prev_zt_df.columns and prev_zt_count > 0:
            prev_codes = set(prev_zt_df["code"].tolist())
            promo_rate_all = round(len(prev_codes & today_zt_codes) / len(prev_codes) * 100.0, 2)

            if "昨日连板数" in prev_zt_df.columns:
                prev_lb = to_numeric_safe(prev_zt_df["昨日连板数"]).fillna(1)
                first_codes = set(prev_zt_df.loc[prev_lb == 1, "code"].tolist())
                high_codes = set(prev_zt_df.loc[prev_lb >= 2, "code"].tolist())
                if first_codes:
                    promo_rate_1to2 = round(len(first_codes & today_zt_codes) / len(first_codes) * 100.0, 2)
                if high_codes:
                    promo_rate_high = round(len(high_codes & today_zt_codes) / len(high_codes) * 100.0, 2)

    sh_sz_amount_yi = None
    sh_pct = cyb_pct = csi1000_pct = small_cap_pct = None
    if not indices_df.empty:
        idx_map = indices_df.set_index("symbol")
        if "sh000001" in idx_map.index and "sz399001" in idx_map.index:
            sh_sz_amount_yi = round(
                float(idx_map.loc["sh000001", "amount_yi"])
                + float(idx_map.loc["sz399001", "amount_yi"]),
                2,
            )
        if "sh000001" in idx_map.index and pd.notna(idx_map.loc["sh000001", "pct_chg"]):
            sh_pct = float(idx_map.loc["sh000001", "pct_chg"])
        if "sz399006" in idx_map.index and pd.notna(idx_map.loc["sz399006", "pct_chg"]):
            cyb_pct = float(idx_map.loc["sz399006", "pct_chg"])
        if "sh000852" in idx_map.index and pd.notna(idx_map.loc["sh000852", "pct_chg"]):
            csi1000_pct = float(idx_map.loc["sh000852", "pct_chg"])
        if "sz399303" in idx_map.index and pd.notna(idx_map.loc["sz399303", "pct_chg"]):
            small_cap_pct = float(idx_map.loc["sz399303", "pct_chg"])

    up_count = down_count = flat_count = up_ge5_count = down_le5_count = None
    market_median_pct = market_avg_pct = None
    dist_bins: dict[str, int | None] = {
        k: None
        for k in (
            "dist_zt", "dist_gt7", "dist_5_7", "dist_3_5", "dist_0_3",
            "dist_flat", "dist_n0_3", "dist_n3_5", "dist_n5_7", "dist_lt_n7", "dist_dt",
        )
    }
    spot_code_col, _, spot_zdf_col, _, _ = _resolve_spot_columns(spot_df)
    if not spot_df.empty and spot_zdf_col:
        zdf_s = to_numeric_safe(spot_df[spot_zdf_col])
        valid_mask = zdf_s.notna()
        valid = zdf_s[valid_mask]
        if not valid.empty:
            up_count = int((valid > 0.0001).sum())
            down_count = int((valid < -0.0001).sum())
            flat_count = int(((valid >= -0.0001) & (valid <= 0.0001)).sum())
            up_ge5_count = int((valid >= 5.0).sum())
            down_le5_count = int((valid <= -5.0).sum())
            market_median_pct = round(float(valid.median()), 2)
            market_avg_pct = round(float(valid.mean()), 2)

            zt_codes = set(zt_df["code"].astype(str)) if (not zt_df.empty and "code" in zt_df.columns) else set()
            dt_codes = set(dt_df["code"].astype(str)) if (not dt_df.empty and "code" in dt_df.columns) else set()
            if spot_code_col:
                spot_codes = spot_df.loc[valid_mask, spot_code_col].astype(str).map(normalize_code)
                non_lim = valid[~spot_codes.isin(zt_codes | dt_codes)]
            else:
                non_lim = valid

            dist_bins = {
                "dist_zt": zt_count,
                "dist_gt7": int((non_lim > 7.0).sum()),
                "dist_5_7": int(((non_lim > 5.0) & (non_lim <= 7.0)).sum()),
                "dist_3_5": int(((non_lim > 3.0) & (non_lim <= 5.0)).sum()),
                "dist_0_3": int(((non_lim > 0.0001) & (non_lim <= 3.0)).sum()),
                "dist_flat": int(((non_lim >= -0.0001) & (non_lim <= 0.0001)).sum()),
                "dist_n0_3": int(((non_lim < -0.0001) & (non_lim >= -3.0)).sum()),
                "dist_n3_5": int(((non_lim < -3.0) & (non_lim >= -5.0)).sum()),
                "dist_n5_7": int(((non_lim < -5.0) & (non_lim >= -7.0)).sum()),
                "dist_lt_n7": int((non_lim < -7.0).sum()),
                "dist_dt": dt_count,
            }

    stats_row = {
        "trade_date": trade_date_str,
        "sh_pct_chg": sh_pct,
        "cyb_pct_chg": cyb_pct,
        "csi1000_pct_chg": csi1000_pct,
        "small_cap_pct_chg": small_cap_pct,
        "sh_sz_amount_yi": sh_sz_amount_yi,
        "zt_count": zt_count,
        "zb_count": zb_count,
        "zb_rate_pct": zb_rate,
        "dt_count": dt_count,
        "max_lb": max_lb,
        "multi_lb_count": multi_lb_count,
        "prev_zt_count": prev_zt_count,
        "prev_zt_avg_pct": prev_zt_avg_pct,
        "prev_zt_first_avg_pct": prev_zt_first_avg_pct,
        "prev_zt_high_avg_pct": prev_zt_high_avg_pct,
        "prev_zt_big_loss_count": prev_zt_big_loss_count,
        "prev_zt_severe_loss_count": prev_zt_severe_loss_count,
        "promo_rate_all_pct": promo_rate_all,
        "promo_rate_1to2_pct": promo_rate_1to2,
        "promo_rate_high_pct": promo_rate_high,
        "up_count": up_count,
        "down_count": down_count,
        "flat_count": flat_count,
        "up_ge5_count": up_ge5_count,
        "down_le5_count": down_le5_count,
        "market_median_pct": market_median_pct,
        "market_avg_pct": market_avg_pct,
        **dist_bins,
        "hot_concepts_top5": "|".join(hot_concepts[:5]),
        "hot_industries_top5": "|".join(hot_industries[:5]),
    }

    series_path = MARKET_STATS_PATH
    if series_path.exists():
        old_df = pd.read_parquet(series_path)
        prev_same = old_df[old_df["trade_date"] == trade_date_str]
        if not prev_same.empty:
            prev_rec = prev_same.iloc[-1]
            for keep_col in (
                "up_count", "down_count", "flat_count",
                "up_ge5_count", "down_le5_count",
                "market_median_pct", "market_avg_pct",
                "dist_zt", "dist_gt7", "dist_5_7", "dist_3_5", "dist_0_3",
                "dist_flat", "dist_n0_3", "dist_n3_5", "dist_n5_7", "dist_lt_n7", "dist_dt",
            ):
                if stats_row.get(keep_col) is None and keep_col in prev_rec.index and pd.notna(prev_rec[keep_col]):
                    stats_row[keep_col] = prev_rec[keep_col]
        old_df = old_df[old_df["trade_date"] != trade_date_str]
        merged = pd.concat([old_df, pd.DataFrame([stats_row])], ignore_index=True)
        merged = merged.sort_values("trade_date").reset_index(drop=True)
    else:
        merged = pd.DataFrame([stats_row])

    save_dataframe(merged, series_path, export_csv=export_csv)
    return stats_row
