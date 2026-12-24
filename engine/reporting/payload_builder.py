"""前端看板 JSON/JS 数据载荷与 manifest.json/manifest.js 生成模块。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

from ..collectors.utils import normalize_code
from ..intraday_analyzer import (
    IntradayContext,
    IntradayProfile,
    analyze_stock_intraday,
    build_index_sparklines,
    build_intraday_sparkline,
)
from ..leader_selector import StockRoleCard, ThemeRoleAnalysis
from ..paths import DAILY_BOARDS_DIR, MARKET_STATS_PATH, RESULTS_DIR
from ..position_advisor import PositionAdvice
from ..sentiment_cycle import MarketSentiment, ThemeCycleStatus, compute_sentiment_score
from ..theme_radar import ThemeSignal
from .ladder_builder import build_ladder_payload, normalize_seal_hhmmss


def serialize_card(c: StockRoleCard) -> dict[str, Any]:
    ip = c.intraday
    seal = f"{c.first_seal_time[:2]}:{c.first_seal_time[2:4]}" if len(c.first_seal_time) >= 4 else "-"
    return {
        "role": c.role,
        "code": c.code,
        "name": c.name,
        "concept": c.concept,
        "status": c.status,
        "lb_days": c.lb_days,
        "pct_chg": round(float(c.pct_chg), 2),
        "amount_yi": round(float(c.amount_yi), 2),
        "float_mv_yi": round(float(c.float_mv_yi), 1),
        "seal_fmt": seal,
        "seal_amount_yi": c.seal_amount_yi,
        "sub_tags": c.sub_tags,
        "primary_driver": c.primary_driver,
        "intraday_pattern": ip.pattern if (ip and ip.has_data) else "",
        "intraday_score": ip.intraday_score if (ip and ip.has_data) else None,
    }


def load_market_series_tail(up_to_date: str, limit: int = 30) -> list[dict[str, Any]]:
    if not MARKET_STATS_PATH.exists():
        return []
    df = pd.read_parquet(MARKET_STATS_PATH).sort_values("trade_date")
    df = df[(df["zt_count"] > 0) & (df["trade_date"] <= up_to_date)].tail(limit).reset_index(drop=True)
    out: list[dict[str, Any]] = []
    for idx_i, r in df.iterrows():
        zt = int(r["zt_count"])
        dt_cnt = int(r["dt_count"])
        max_lb = int(r["max_lb"])
        multi_lb = int(r["multi_lb_count"])
        zb_rate = float(r["zb_rate_pct"])
        prev_avg = float(r["prev_zt_avg_pct"]) if pd.notna(r.get("prev_zt_avg_pct")) else 0.0
        promo_1to2 = float(r["promo_rate_1to2_pct"]) if pd.notna(r.get("promo_rate_1to2_pct")) else 0.0
        promo_high = float(r["promo_rate_high_pct"]) if pd.notna(r.get("promo_rate_high_pct")) else 0.0
        prev_row = df.iloc[idx_i - 1] if idx_i > 0 else None
        score = compute_sentiment_score(r, prev_row)
        prev_first = float(r["prev_zt_first_avg_pct"]) if ("prev_zt_first_avg_pct" in r.index and pd.notna(r["prev_zt_first_avg_pct"])) else None
        prev_high = float(r["prev_zt_high_avg_pct"]) if ("prev_zt_high_avg_pct" in r.index and pd.notna(r["prev_zt_high_avg_pct"])) else None
        prev_sev = int(r["prev_zt_severe_loss_count"]) if ("prev_zt_severe_loss_count" in r.index and pd.notna(r["prev_zt_severe_loss_count"])) else None

        out.append(
            {
                "trade_date": str(r["trade_date"]),
                "zt_count": zt,
                "zb_count": int(r["zb_count"]),
                "dt_count": dt_cnt,
                "max_lb": max_lb,
                "multi_lb_count": multi_lb,
                "zb_rate_pct": round(zb_rate, 1),
                "sh_sz_amount_yi": round(float(r["sh_sz_amount_yi"]), 0) if pd.notna(r.get("sh_sz_amount_yi")) else None,
                "promo_rate_1to2_pct": round(promo_1to2, 1) if pd.notna(r.get("promo_rate_1to2_pct")) else None,
                "promo_rate_high_pct": round(promo_high, 1) if pd.notna(r.get("promo_rate_high_pct")) else None,
                "prev_zt_avg_pct": round(prev_avg, 2) if pd.notna(r.get("prev_zt_avg_pct")) else None,
                "prev_zt_first_avg_pct": round(prev_first, 2) if prev_first is not None else None,
                "prev_zt_high_avg_pct": round(prev_high, 2) if prev_high is not None else None,
                "prev_zt_severe_loss_count": prev_sev,
                "market_median_pct": round(float(r["market_median_pct"]), 2) if pd.notna(r.get("market_median_pct")) else None,
                "market_avg_pct": round(float(r["market_avg_pct"]), 2) if pd.notna(r.get("market_avg_pct")) else None,
                "score": score,
            }
        )
    return out


def load_index_history(up_to_date: str, limit: int = 30) -> dict[str, list[dict[str, Any]]]:
    """读取截至 up_to_date 最近 limit 个交易日各核心指数的 OHLC K线与成交额走势。"""
    all_idx_files = sorted(
        p for p in DAILY_BOARDS_DIR.glob("*/indices_daily.parquet") if p.parent.name <= up_to_date
    )[-limit:]
    out: dict[str, list[dict[str, Any]]] = {}
    for p in all_idx_files:
        try:
            df = pd.read_parquet(p)
        except Exception:
            continue
        if df.empty or "symbol" not in df.columns:
            continue
        td = p.parent.name
        for _, r in df.iterrows():
            sym = str(r.get("symbol", "")).strip()
            if not sym or pd.isna(r.get("close")):
                continue
            close_v = round(float(r["close"]), 2)
            open_v = round(float(r["open"]), 2) if pd.notna(r.get("open")) else close_v
            high_v = round(float(r["high"]), 2) if pd.notna(r.get("high")) else max(open_v, close_v)
            low_v = round(float(r["low"]), 2) if pd.notna(r.get("low")) else min(open_v, close_v)
            out.setdefault(sym, []).append(
                {
                    "trade_date": td,
                    "open": open_v,
                    "high": high_v,
                    "low": low_v,
                    "close": close_v,
                    "pct_chg": round(float(r["pct_chg"]), 2) if pd.notna(r.get("pct_chg")) else None,
                    "amount_yi": round(float(r["amount_yi"]), 1) if pd.notna(r.get("amount_yi")) else None,
                }
            )
    return out


def load_index_summary(trade_date: str) -> dict[str, dict[str, Any]]:
    """读取当日及前一日各核心指数收盘点位、涨跌幅与成交额放缩量。"""
    cur_p = DAILY_BOARDS_DIR / trade_date / "indices_daily.parquet"
    if not cur_p.exists():
        return {}
    cur_df = pd.read_parquet(cur_p)
    if cur_df.empty:
        return {}

    prev_map: dict[str, pd.Series] = {}
    all_idx_files = sorted(DAILY_BOARDS_DIR.glob("*/indices_daily.parquet"))
    prev_candidates = [p for p in all_idx_files if p.parent.name < trade_date]
    if prev_candidates:
        prev_df = pd.read_parquet(prev_candidates[-1])
        if not prev_df.empty and "symbol" in prev_df.columns:
            for _, pr in prev_df.iterrows():
                prev_map[str(pr["symbol"])] = pr

    out: dict[str, dict[str, Any]] = {}
    for _, r in cur_df.iterrows():
        sym = str(r.get("symbol", ""))
        close_v = round(float(r["close"]), 2) if pd.notna(r.get("close")) else None
        pct_v = round(float(r["pct_chg"]), 2) if pd.notna(r.get("pct_chg")) else None
        amt_v = round(float(r["amount_yi"]), 1) if pd.notna(r.get("amount_yi")) else None
        delta_yi = None
        delta_pct = None
        pr = prev_map.get(sym)
        if pr is not None and amt_v is not None and pd.notna(pr.get("amount_yi")):
            prev_amt = float(pr["amount_yi"])
            delta_yi = round(amt_v - prev_amt, 1)
            if prev_amt > 0:
                delta_pct = round((amt_v / prev_amt - 1.0) * 100.0, 1)
        out[sym] = {
            "name": str(r.get("name", sym)),
            "close": close_v,
            "pct_chg": pct_v,
            "amount_yi": amt_v,
            "amount_delta_yi": delta_yi,
            "amount_delta_pct": delta_pct,
        }

    # 若当日 indices_daily.parquet 缺失个别指数，则从共享 indices_kline.json 补齐
    kline_json = RESULTS_DIR / "daily" / "indices_kline.json"
    if kline_json.exists():
        try:
            k_bundle = json.loads(kline_json.read_text(encoding="utf-8"))
            name_fallback = {"ths883418": "微盘股指数", "sh000001": "上证指数", "sz399001": "深证成指", "sz399006": "创业板指", "sh000852": "中证1000", "sz399303": "国证2000", "sh000688": "科创50"}
            for sym, k_entry in k_bundle.items():
                if sym in out:
                    continue
                daily_bars = (k_entry or {}).get("daily") or []
                idx_pos = next((i for i, b in enumerate(daily_bars) if b.get("t") == trade_date), -1)
                if idx_pos < 0:
                    continue
                b = daily_bars[idx_pos]
                amt_v = round(float(b["a"]), 1) if b.get("a") is not None else None
                prev_b = daily_bars[idx_pos - 1] if idx_pos > 0 else None
                delta_yi = None
                delta_pct = None
                if prev_b and amt_v is not None and prev_b.get("a") is not None:
                    prev_amt = float(prev_b["a"])
                    delta_yi = round(amt_v - prev_amt, 1)
                    if prev_amt > 0:
                        delta_pct = round((amt_v / prev_amt - 1.0) * 100.0, 1)
                out[sym] = {
                    "name": name_fallback.get(sym, sym),
                    "close": round(float(b["c"]), 2) if b.get("c") is not None else None,
                    "pct_chg": round(float(b["p"]), 2) if b.get("p") is not None else None,
                    "amount_yi": amt_v,
                    "amount_delta_yi": delta_yi,
                    "amount_delta_pct": delta_pct,
                }
        except Exception:
            pass
    return out


def build_daily_payload(
    *,
    trade_date: str,
    ms: MarketSentiment,
    clusters: list[ThemeSignal],
    cluster_cycles: dict[str, ThemeCycleStatus],
    cluster_roles: dict[str, ThemeRoleAnalysis],
    themes: list[ThemeSignal],
    theme_cycles: dict[str, ThemeCycleStatus],
    theme_roles: dict[str, ThemeRoleAnalysis],
    ebb_mainlines: list[ThemeSignal],
    ebb_cycles: dict[str, ThemeCycleStatus],
    ebb_roles: dict[str, ThemeRoleAnalysis] | None = None,
    emerging_candidates: list[dict[str, Any]],
    broad_refs: dict[str, pd.DataFrame],
    advice: PositionAdvice,
    intraday_ctx: IntradayContext,
    watch_concepts: list[str] | None = None,
) -> dict[str, Any]:
    clusters_payload = []
    for cl in clusters:
        cc = cluster_cycles[cl.concept]
        ra = cluster_roles.get(cl.concept)
        clusters_payload.append(
            {
                "concept": cl.concept,
                "concept_tier": cl.concept_tier,
                "stage": cc.stage,
                "sub_label": cc.sub_label,
                "reasons": cc.reasons,
                "resonance": cl.resonance_tag,
                "zt_count": cl.zt_count,
                "max_lb": cl.max_lb,
                "multi_lb_count": cl.multi_lb_count,
                "zb_count": cl.zb_count,
                "dt_count": cl.dt_count,
                "zt_amount_yi": cl.zt_amount_yi,
                "leader_sample": cl.leader_sample,
                "cards": [serialize_card(c) for c in ra.all_cards] if ra else [],
            }
        )

    themes_payload = []
    for t in themes:
        tc = theme_cycles[t.concept]
        ra = theme_roles[t.concept]
        mini_hist = []
        if not t.history.empty:
            for _, hr in t.history.tail(10).iterrows():
                mini_hist.append(
                    {
                        "trade_date": str(hr["trade_date"]),
                        "zt_count": int(hr["zt_count"]),
                        "max_lb": int(hr["max_lb"]),
                    }
                )
        themes_payload.append(
            {
                "concept": t.concept,
                "concept_tier": t.concept_tier,
                "stage": tc.stage,
                "sub_label": tc.sub_label,
                "reasons": tc.reasons,
                "resonance": t.resonance_tag,
                "zt_count": t.zt_count,
                "constituent_count": t.constituent_count,
                "core_zt_count": t.core_zt_count,
                "purity_pct": t.purity_pct,
                "merged_aliases": t.merged_aliases,
                "zt_ratio_pct": t.zt_ratio_pct,
                "max_lb": t.max_lb,
                "multi_lb_count": t.multi_lb_count,
                "zb_count": t.zb_count,
                "dt_count": t.dt_count,
                "promo_rate_pct": t.promo_rate_pct,
                "zt_amount_yi": t.zt_amount_yi,
                "active_days_5d": t.active_days_5d,
                "leader_sample": t.leader_sample,
                "mini_history": mini_hist,
                "cards": [serialize_card(c) for c in ra.all_cards],
            }
        )

    ebb_payload = []
    ebb_roles_map = ebb_roles or {}
    for em in ebb_mainlines:
        ec = ebb_cycles[em.concept]
        e_ra = ebb_roles_map.get(em.concept)
        ebb_payload.append(
            {
                "concept": em.concept,
                "peak_zt_10d": em.peak_zt_10d,
                "zt_count": em.zt_count,
                "constituent_count": em.constituent_count,
                "zt_ratio_pct": em.zt_ratio_pct,
                "zb_count": em.zb_count,
                "dt_count": em.dt_count,
                "stage": ec.stage,
                "sub_label": ec.sub_label,
                "reasons": ec.reasons,
                "leader_sample": em.leader_sample,
                "cards": [serialize_card(c) for c in e_ra.all_cards] if e_ra else [],
            }
        )

    broad_df = broad_refs.get("broad_concepts", pd.DataFrame())
    ind_df = broad_refs.get("industries", pd.DataFrame())

    zt_seal_by_code: dict[str, float] = {}
    zt_p = DAILY_BOARDS_DIR / trade_date / "zt_pool.parquet"
    zt_all_df = pd.read_parquet(zt_p) if zt_p.exists() else pd.DataFrame()
    if not zt_all_df.empty and "封板资金" in zt_all_df.columns:
        for _, zsr in zt_all_df.iterrows():
            zcd = normalize_code(str(zsr.get("code", "") or zsr.get("代码", "")))
            zs_val = pd.to_numeric(zsr.get("封板资金"), errors="coerce")
            if zcd and pd.notna(zs_val) and float(zs_val) > 0:
                zt_seal_by_code[zcd] = round(float(zs_val) / 1e8, 2)

    intraday_details: dict[str, dict[str, Any]] = {}

    def _register_intraday_profile(code: str, pct_chg: float, ip: IntradayProfile | None) -> None:
        if not ip or not ip.has_data or code in intraday_details:
            return
        spark = build_intraday_sparkline(intraday_ctx, code=code, pct_chg=pct_chg, step=3)
        intraday_details[code] = {
            "intraday_score": ip.intraday_score,
            "intraday_pattern": ip.pattern,
            "open_pct": ip.open_pct,
            "high_pct": ip.high_pct,
            "low_pct": ip.low_pct,
            "close_pct": ip.close_pct,
            "amplitude_pct": ip.amplitude_pct,
            "above_vwap_ratio_pct": ip.above_vwap_ratio_pct,
            "close_vs_vwap_pct": ip.close_vs_vwap_pct,
            "first_touch_time": ip.first_touch_time,
            "pullup_minutes": ip.pullup_minutes,
            "sealed_minutes": ip.sealed_minutes,
            "max_retrace_after_touch_pct": ip.max_retrace_after_touch_pct,
            "open_3m_amount_yi": ip.open_3m_amount_yi,
            "open_3m_ratio_pct": ip.open_3m_ratio_pct,
            "am_amount_ratio_pct": ip.am_amount_ratio_pct,
            "tail_30m_amount_ratio_pct": ip.tail_30m_amount_ratio_pct,
            "tail_30m_chg_pct": ip.tail_30m_chg_pct,
            "index_resonance_tag": ip.index_resonance_tag,
            "index_move_during_pullup_pct": ip.index_move_during_pullup_pct,
            "next_day_bid_anchor": ip.next_day_bid_anchor,
            "seal_amount_yi": zt_seal_by_code.get(normalize_code(code)),
            "ref_index": "sz399006" if str(code).startswith(("300", "301", "688")) else "sh000001",
            "sparkline": spark,
        }

    for ra_map in (cluster_roles, theme_roles, ebb_roles_map):
        for ra in ra_map.values():
            for c in ra.all_cards:
                _register_intraday_profile(c.code, c.pct_chg, c.intraday)

    if not zt_all_df.empty and intraday_ctx is not None and intraday_ctx.available:
        for _, zr in zt_all_df.iterrows():
            zcode = str(zr.get("code", "") or zr.get("代码", "")).strip().zfill(6)
            if not zcode or zcode in intraday_details:
                continue
            zpct = pd.to_numeric(zr.get("涨跌幅"), errors="coerce")
            zpct_f = float(zpct) if pd.notna(zpct) else 10.0
            zlb = int(pd.to_numeric(zr.get("连板数"), errors="coerce") or 1)
            zturn = float(pd.to_numeric(zr.get("换手率"), errors="coerce") or 0.0)
            zopen = int(pd.to_numeric(zr.get("炸板次数"), errors="coerce") or 0)
            zseal = normalize_seal_hhmmss(zr.get("首次封板时间"))
            zseal_fmt = f"{zseal[:2]}:{zseal[2:4]}:{zseal[4:6]}" if len(zseal) >= 6 else "-"
            zip_prof = analyze_stock_intraday(
                intraday_ctx,
                code=zcode,
                pct_chg=zpct_f,
                status="涨停",
                lb_days=zlb,
                turnover_pct=zturn,
                open_times=zopen,
                first_seal_time=zseal_fmt,
            )
            _register_intraday_profile(zcode, zpct_f, zip_prof)

    active_theme_scores = {t.concept: t.continuity_score for t in themes}
    intraday_patterns = {c: str(v.get("intraday_pattern", "")) for c, v in intraday_details.items()}
    ladder_payload = build_ladder_payload(
        trade_date,
        active_theme_scores,
        themes=themes,
        ebb_mainlines=ebb_mainlines,
        intraday_patterns=intraday_patterns,
        intraday_ctx=intraday_ctx,
    )
    market_series = load_market_series_tail(trade_date, limit=30)
    m = ms.metrics
    market_deltas: dict[str, float | int | None] = {}
    if len(market_series) >= 2 and market_series[-1]["trade_date"] == trade_date:
        prev_row = market_series[-2]
        market_deltas = {
            "score_delta": round(float(ms.score) - float(prev_row["score"]), 1),
            "zt_delta": int(m["zt_count"]) - int(prev_row["zt_count"]),
            "dt_delta": int(m["dt_count"]) - int(prev_row["dt_count"]),
            "zb_rate_delta_pct": round(float(m["zb_rate_pct"]) - float(prev_row.get("zb_rate_pct") or 0.0), 1),
            "max_lb_delta": int(m["max_lb"]) - int(prev_row["max_lb"]),
            "multi_lb_delta": int(m["multi_lb_count"]) - int(prev_row.get("multi_lb_count") or 0),
            "prev_zt_avg_delta_pct": (
                round(float(m["prev_zt_avg_pct"]) - float(prev_row["prev_zt_avg_pct"]), 2)
                if prev_row.get("prev_zt_avg_pct") is not None else None
            ),
            "prev_zt_high_avg_delta_pct": (
                round(float(m["prev_zt_high_avg_pct"]) - float(prev_row["prev_zt_high_avg_pct"]), 2)
                if (m.get("prev_zt_high_avg_pct") is not None and prev_row.get("prev_zt_high_avg_pct") is not None)
                else None
            ),
            "promo_1to2_delta_pct": (
                round(float(m["promo_rate_1to2_pct"]) - float(prev_row["promo_rate_1to2_pct"]), 1)
                if prev_row.get("promo_rate_1to2_pct") is not None else None
            ),
        }

    index_summary = load_index_summary(trade_date)
    index_history = load_index_history(trade_date, limit=30)

    # 优先以近 30 日上证+深证指数日成交额计算精确 30 日均量能
    sh_map = {x["trade_date"]: x.get("amount_yi") for x in index_history.get("sh000001", [])}
    sz_map = {x["trade_date"]: x.get("amount_yi") for x in index_history.get("sz399001", [])}
    sh_sz_30 = [
        float(sh_map[d]) + float(sz_map[d])
        for d in sorted(set(sh_map) & set(sz_map))
        if sh_map[d] is not None and sz_map[d] is not None
    ][-30:]
    amt_avg_30_yi = round(sum(sh_sz_30) / len(sh_sz_30), 1) if sh_sz_30 else None

    prev_closes = {
        sym: float(bars[-2]["close"])
        for sym, bars in index_history.items()
        if len(bars) >= 2 and bars[-1].get("trade_date") == trade_date and bars[-2].get("close")
    }
    index_sparklines = build_index_sparklines(
        intraday_ctx,
        sh_pct_chg=float(m.get("sh_pct_chg", 0.0)),
        sz_pct_chg=(index_summary.get("sz399001") or {}).get("pct_chg"),
        cyb_pct_chg=float(m.get("cyb_pct_chg", 0.0)),
        csi1000_pct_chg=m.get("csi1000_pct_chg"),
        small_cap_pct_chg=m.get("small_cap_pct_chg"),
        micro_pct_chg=(index_summary.get("ths883418") or {}).get("pct_chg"),
        prev_closes=prev_closes,
        step=3,
    )

    return {
        "trade_date": trade_date,
        "has_intraday": intraday_ctx.available,
        "watch_concepts": watch_concepts or [],
        "market_sentiment": {
            "stage": ms.stage,
            "score": ms.score,
            "metrics": ms.metrics,
            "deltas": market_deltas,
            "reasons": ms.reasons,
        },
        "position_advice": {
            "max_total_position_pct": advice.max_total_position_pct,
            "max_single_position_pct": advice.max_single_position_pct,
            "stance": advice.stance,
            "allowed_roles": advice.allowed_roles,
            "avoid_warning": advice.avoid_warning,
            "risk_overrides": advice.risk_overrides,
        },
        "market_series": market_series,
        "amt_avg_30_yi": amt_avg_30_yi,
        "index_sparklines": index_sparklines,
        "index_summary": index_summary,
        "index_history": index_history,
        "ladder": ladder_payload,
        "intraday_details": intraday_details,
        "clusters": clusters_payload,
        "themes": themes_payload,
        "ebb_mainlines": ebb_payload,
        "broad_concepts": (
            [{"concept": str(r["concept"]), "zt_count": int(r["zt_count"]), "max_lb": int(r["max_lb"])} for _, r in broad_df.iterrows()]
            if not broad_df.empty
            else []
        ),
        "industries": (
            [{"industry": str(r["industry"]), "zt_count": int(r["zt_count"]), "max_lb": int(r["max_lb"])} for _, r in ind_df.iterrows()]
            if not ind_df.empty
            else []
        ),
        "emerging_candidates": emerging_candidates,
        "naming_clues": broad_refs.get("naming_clues") or [],
        "uncovered_zt_stocks": ladder_payload.get("uncovered_zt_stocks", []),
    }


def update_daily_manifest() -> Path:
    """扫描 results/daily/ 下所有复盘数据文件，生成供独立前端 web/ 读取的 manifest.json 与 manifest.js。"""
    daily_root = RESULTS_DIR / "daily"
    entries: list[dict[str, Any]] = []
    for p in sorted(daily_root.glob("*/*/review_data.json"), reverse=True):
        try:
            obj = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        date_str = str(obj.get("trade_date", p.parent.name))
        month_str = p.parent.parent.name
        ms = obj.get("market_sentiment", {})
        metrics = ms.get("metrics", {})
        entries.append(
            {
                "trade_date": date_str,
                "market_stage": ms.get("stage", ""),
                "score": ms.get("score", 0),
                "zt_count": metrics.get("zt_count", 0),
                "dt_count": metrics.get("dt_count", 0),
                "data_json": f"{month_str}/{date_str}/review_data.json",
                "data_js": f"{month_str}/{date_str}/review_data.js",
                "md_path": f"{month_str}/{date_str}/review_report.md",
            }
        )

    manifest_obj = {"dates": entries}
    manifest_json = daily_root / "manifest.json"
    manifest_js = daily_root / "manifest.js"
    manifest_json.write_text(json.dumps(manifest_obj, ensure_ascii=False, indent=2), encoding="utf-8")
    manifest_js.write_text(
        f"window.__REPORT_MANIFEST__ = {json.dumps(manifest_obj, ensure_ascii=False)};\n",
        encoding="utf-8",
    )
    return manifest_json
