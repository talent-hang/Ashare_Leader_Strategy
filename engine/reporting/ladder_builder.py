"""连板天梯图结构化构建模块（与第三部分精准细分题材及人工维护名单保持严格一致）。"""

from __future__ import annotations

from typing import Any

import pandas as pd

from ..collectors.taxonomy import (
    BROAD_CONCEPTS,
    TECH_AFFINITY_CONCEPTS,
    _parse_hot_concepts_list,
    _split_concepts,
    canonical_concept_name,
    get_theme_override_maps,
    is_tech_affinity_stock,
    is_valid_concept,
)
from ..collectors.utils import normalize_code
from ..intraday_analyzer import IntradayContext
from ..leader_selector import _detect_primary_driver
from ..paths import DAILY_BOARDS_DIR
from ..theme_radar import ThemeSignal


def normalize_seal_hhmmss(val: Any) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return "150000"
    s = str(val).strip()
    if s.endswith(".0"):
        s = s[:-2]
    digits = "".join(ch for ch in s if ch.isdigit())
    if not digits:
        return "150000"
    if len(digits) <= 5:
        digits = digits.zfill(6)
    elif len(digits) > 6:
        digits = digits[:6]
    return digits


def _classify_ladder_board_type(
    *,
    code: str,
    seal_raw: str,
    open_num: int,
    turn_pct: float,
    intraday_patterns: dict[str, str],
    intraday_ctx: IntradayContext | None,
) -> str:
    """区分涨停板类型：一字 / T字 / N炸 / 秒板 / 换手 / 尾盘。"""
    ipat = intraday_patterns.get(code, "")
    if ipat == "缩量一字":
        return "一字"
    if ipat == "T字换手回封":
        return "T字"

    if intraday_ctx is not None and intraday_ctx.available and seal_raw <= "093010":
        df_1m = intraday_ctx.get_stock_df(code)
        if not df_1m.empty:
            hi = float(df_1m["high"].max())
            lo = float(df_1m["low"].min())
            if hi > 0:
                amp_pct = (hi - lo) / hi * 100.0
                if amp_pct <= 0.35 and open_num == 0:
                    return "一字"
                return "T字"

    if open_num > 0:
        return "T字" if seal_raw <= "093005" else f"{open_num}炸"
    if seal_raw <= "093005":
        return "一字" if turn_pct < 3.5 else "T字"
    if seal_raw <= "093500":
        return "秒板"
    if seal_raw >= "143000":
        return "尾盘"
    return "换手"


def _fmt_hhmmss(s_raw: str) -> str:
    if len(s_raw) >= 6:
        return f"{s_raw[:2]}:{s_raw[2:4]}:{s_raw[4:6]}"
    if len(s_raw) >= 4:
        return f"{s_raw[:2]}:{s_raw[2:4]}"
    return "-"


def build_ladder_payload(
    trade_date: str,
    active_theme_scores: dict[str, float],
    *,
    themes: list[ThemeSignal] | None = None,
    ebb_mainlines: list[ThemeSignal] | None = None,
    intraday_patterns: dict[str, str] | None = None,
    intraday_ctx: IntradayContext | None = None,
) -> dict[str, Any]:
    """构建当日全市场连板天梯图数据，组内按首次封板时间排序。"""
    zt_p = DAILY_BOARDS_DIR / trade_date / "zt_pool.parquet"
    if not zt_p.exists():
        return {"total_zt": 0, "first_board_count": 0, "multi_board_count": 0, "levels": []}
    df = pd.read_parquet(zt_p)
    if df.empty:
        return {"total_zt": 0, "first_board_count": 0, "multi_board_count": 0, "levels": []}

    work = df.copy()
    work["lb_num"] = pd.to_numeric(work.get("连板数"), errors="coerce").fillna(1).astype(int)
    work["amt_yi"] = (pd.to_numeric(work.get("成交额"), errors="coerce").fillna(0.0) / 1e8).round(2)
    work["mv_yi"] = (pd.to_numeric(work.get("流通市值"), errors="coerce").fillna(0.0) / 1e8).round(1)
    work["turn_pct"] = pd.to_numeric(work.get("换手率"), errors="coerce").fillna(0.0).round(2)
    work["open_num"] = pd.to_numeric(work.get("炸板次数"), errors="coerce").fillna(0).astype(int)
    work["pct_num"] = pd.to_numeric(work.get("涨跌幅"), errors="coerce").fillna(10.0).round(2)
    work["close_num"] = pd.to_numeric(work.get("最新价"), errors="coerce").round(2)
    work["seal_amt_yi"] = (pd.to_numeric(work.get("封板资金"), errors="coerce").fillna(0.0) / 1e8).round(2)
    raw_seal_col = work["首次封板时间"] if "首次封板时间" in work.columns else pd.Series(["150000"] * len(work), index=work.index)
    work["seal_str"] = raw_seal_col.map(normalize_seal_hhmmss)
    raw_last_seal_col = work["最后封板时间"] if "最后封板时间" in work.columns else raw_seal_col
    work["last_seal_str"] = raw_last_seal_col.map(normalize_seal_hhmmss)

    ipat_map = intraday_patterns or {}
    first_cnt = int((work["lb_num"] == 1).sum())
    multi_cnt = int((work["lb_num"] >= 2).sum())
    levels: list[dict[str, Any]] = []
    uncovered_stocks: list[dict[str, Any]] = []

    theme_order = [t.concept for t in (themes or [])] or list(active_theme_scores.keys())
    theme_set = set(theme_order)
    ebb_order = [e.concept for e in (ebb_mainlines or []) if e.concept not in theme_set]
    alias_by_theme: dict[str, set[str]] = {}
    for t in (themes or []):
        aliases = {canonical_concept_name(t.concept)}
        for al in (getattr(t, "merged_aliases", None) or []):
            ca = canonical_concept_name(str(al))
            if ca:
                aliases.add(ca)
        alias_by_theme[t.concept] = aliases
    for cn in theme_order:
        alias_by_theme.setdefault(cn, {canonical_concept_name(cn)})
    for cn in ebb_order:
        alias_by_theme.setdefault(cn, {canonical_concept_name(cn)})

    ovr = get_theme_override_maps()
    theme_core_ovr = ovr["theme_core"]
    theme_excl_ovr = ovr["theme_exclude"]

    def _match_section3_theme(row: pd.Series, code6: str, raw_cset: set[str], target_theme: str) -> bool:
        if code6 in theme_excl_ovr.get(target_theme, set()):
            return False
        if code6 in theme_core_ovr.get(target_theme, set()):
            return True
        aliases = alias_by_theme.get(target_theme, {canonical_concept_name(target_theme)})
        eff_aliases = {a for a in aliases if code6 not in theme_excl_ovr.get(a, set())}
        if not eff_aliases or not (raw_cset & eff_aliases):
            return False
        if target_theme in TECH_AFFINITY_CONCEPTS:
            h_list = _parse_hot_concepts_list(row.get("hot_concepts"))
            if not is_tech_affinity_stock(row.get("sw1"), row.get("sw2"), h_list):
                return False
        return True

    for lb in sorted(work["lb_num"].unique().tolist(), reverse=True):
        grp = work[work["lb_num"] == lb].sort_values(["seal_str", "amt_yi"], ascending=[True, False])
        stocks = []
        for _, r in grp.iterrows():
            code = normalize_code(str(r.get("code", "") or r.get("代码", "")))
            seal_raw = str(r["seal_str"])
            seal_fmt = _fmt_hhmmss(seal_raw)
            last_seal_fmt = _fmt_hhmmss(str(r["last_seal_str"]))
            sw2 = str(r.get("sw2", "") or r.get("所属行业", "") or "").strip()

            raw_clist = _split_concepts(r.get("concepts"))
            raw_cset = set(raw_clist)
            raw_hot = str(r.get("top_hot_concept", "") or "").strip() if pd.notna(r.get("top_hot_concept")) else ""
            top_hot = canonical_concept_name(raw_hot) if raw_hot and is_valid_concept(raw_hot) else ""

            matched_themes = [c for c in theme_order if _match_section3_theme(r, code, raw_cset, c)]
            matched_ebb = [c for c in ebb_order if _match_section3_theme(r, code, raw_cset, c)]
            matched_active = matched_themes + matched_ebb

            if matched_themes:
                forced_hits = [c for c in matched_themes if code in theme_core_ovr.get(c, set())]
                if forced_hits:
                    primary_tag = forced_hits[0]
                elif top_hot and top_hot in matched_themes:
                    primary_tag = top_hot
                else:
                    primary_tag = matched_themes[0]
            elif matched_ebb:
                primary_tag = top_hot if (top_hot and top_hot in matched_ebb) else matched_ebb[0]
            else:
                fallback = _detect_primary_driver(r, sw2, active_theme_scores)
                if fallback and code in theme_excl_ovr.get(fallback, set()):
                    alts = [c for c in raw_clist if c not in BROAD_CONCEPTS and code not in theme_excl_ovr.get(c, set())]
                    fallback = alts[0] if alts else sw2
                primary_tag = fallback or sw2

            open_num = int(r["open_num"])
            turn_pct = float(r["turn_pct"])
            board_type = _classify_ladder_board_type(
                code=code,
                seal_raw=seal_raw,
                open_num=open_num,
                turn_pct=turn_pct,
                intraday_patterns=ipat_map,
                intraday_ctx=intraday_ctx,
            )
            close_val = float(r["close_num"]) if pd.notna(r["close_num"]) else None
            stock_obj = {
                "code": code,
                "name": str(r.get("名称", "")),
                "lb_days": int(lb),
                "pct_chg": float(r["pct_num"]),
                "close": close_val,
                "amount_yi": float(r["amt_yi"]),
                "float_mv_yi": float(r["mv_yi"]),
                "turnover_pct": turn_pct,
                "seal_amount_yi": float(r["seal_amt_yi"]),
                "open_times": open_num,
                "seal_fmt": seal_fmt,
                "last_seal_fmt": last_seal_fmt,
                "seal_sort": seal_raw,
                "zt_stats": str(r.get("涨停统计", "") or "").strip(),
                "board_type": board_type,
                "is_one_word": board_type == "一字",
                "concept_tag": primary_tag or sw2,
                "concepts": matched_active,
                "industry": sw2,
            }
            stocks.append(stock_obj)
            if not matched_active:
                clean_tags = [
                    c for c in raw_clist if c not in BROAD_CONCEPTS and code not in theme_excl_ovr.get(c, set())
                ] or [c for c in raw_clist if code not in theme_excl_ovr.get(c, set())]
                if top_hot and top_hot not in clean_tags and top_hot not in BROAD_CONCEPTS:
                    clean_tags.insert(0, top_hot)
                uncovered_stocks.append(
                    {
                        "code": code,
                        "name": stock_obj["name"],
                        "lb_days": int(lb),
                        "board_type": board_type,
                        "seal_fmt": seal_fmt,
                        "seal_sort": seal_raw,
                        "amount_yi": float(r["amt_yi"]),
                        "industry": sw2,
                        "concept_tag": stock_obj["concept_tag"],
                        "raw_concepts": clean_tags[:3],
                    }
                )
        levels.append({"lb_days": int(lb), "count": len(stocks), "stocks": stocks})

    uncovered_stocks.sort(key=lambda x: (-x["lb_days"], x["seal_sort"], -x["amount_yi"]))
    return {
        "total_zt": int(len(work)),
        "first_board_count": first_cnt,
        "multi_board_count": multi_cnt,
        "levels": levels,
        "uncovered_zt_stocks": uncovered_stocks,
    }
