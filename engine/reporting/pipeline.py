"""每日盘后复盘主控流水线（串联主线雷达 -> 双层周期 -> 四类角色 -> 分时画像 -> 报告落盘）。"""

from __future__ import annotations

from dataclasses import dataclass
import datetime as dt
import json
import logging
from pathlib import Path
from typing import Any

import pandas as pd

from ..collectors.stock_klines import update_ladder_stock_klines
from ..intraday_analyzer import IntradayContext
from ..leader_selector import (
    StockRoleCard,
    ThemeRoleAnalysis,
    analyze_cluster_roles,
    analyze_theme_roles,
    attach_intraday_to_analysis,
    detect_concept_weak_alerts,
)
from ..paths import RESULTS_DIR, load_cycle_rules, load_leader_rules
from ..position_advisor import PositionAdvice, advise_position
from ..sentiment_cycle import MarketSentiment, ThemeCycleStatus, analyze_market_sentiment, classify_theme_cycle
from ..theme_radar import (
    ThemeSignal,
    _load_market_pcts,
    classify_theme_resonance,
    detect_emerging_broad_candidates,
    detect_main_themes,
    detect_naming_clues,
    detect_recent_ebb_mainlines,
    detect_theme_clusters,
    get_broad_sector_reference,
    list_available_theme_dates,
)
from .markdown_writer import build_range_replay_markdown, render_daily_markdown
from .payload_builder import build_daily_payload, update_daily_manifest


@dataclass
class DailyEngineOutput:
    trade_date: str
    market_sentiment: MarketSentiment
    clusters: list[ThemeSignal]
    cluster_cycles: dict[str, ThemeCycleStatus]
    cluster_roles: dict[str, ThemeRoleAnalysis]
    themes: list[ThemeSignal]
    theme_cycles: dict[str, ThemeCycleStatus]
    theme_roles: dict[str, ThemeRoleAnalysis]
    ebb_mainlines: list[ThemeSignal]
    ebb_cycles: dict[str, ThemeCycleStatus]
    emerging_candidates: list[dict[str, Any]]
    broad_refs: dict[str, pd.DataFrame]
    position_advice: PositionAdvice
    report_path: Path
    data_json_path: Path
    candidates_csv_path: Path
    themes_csv_path: Path


def _is_persistent_ebb(
    concept_name: str,
    history_df: pd.DataFrame,
    today_stage: str,
    cycle_rules: dict[str, Any],
) -> bool:
    """若主线/题材自今日起连续 3 天及以上处于退潮期，从报告中剔除。"""
    if today_stage != "退潮期" or history_df is None or history_df.empty:
        return False
    hist = history_df.sort_values("trade_date").reset_index(drop=True)
    n = len(hist)
    if n < 3:
        return False
    consec_ebb = 1
    for idx in range(n - 2, max(-1, n - 5), -1):
        st = classify_theme_cycle(concept_name, hist.iloc[: idx + 1], rules=cycle_rules).stage
        if st == "退潮期":
            consec_ebb += 1
            if consec_ebb >= 3:
                return True
        else:
            break
    return False


def _collect_focus_cards(
    *,
    clusters: list[ThemeSignal],
    cluster_cycles: dict[str, ThemeCycleStatus],
    cluster_roles: dict[str, ThemeRoleAnalysis],
    themes: list[ThemeSignal],
    theme_cycles: dict[str, ThemeCycleStatus],
    theme_roles: dict[str, ThemeRoleAnalysis],
    max_items: int = 16,
) -> list[tuple[StockRoleCard, str]]:
    """合并主线题材簇 + 精准细分题材核心角色标的，供 Markdown 第四部分分时画像使用。"""
    role_priority = {
        "连板总龙头": 1,
        "趋势中军": 2,
        "日内先锋": 3,
        "补涨龙头": 4,
        "退潮/走弱警示": 5,
    }
    best: dict[str, tuple[int, float, StockRoleCard, str]] = {}

    def _consider(card: StockRoleCard, stage: str, source_boost: int) -> None:
        prio = role_priority.get(card.role, 9) * 10 + source_boost
        score = (
            card.intraday.intraday_score
            if (card.intraday and card.intraday.has_data and card.intraday.intraday_score is not None)
            else 50.0
        )
        rank_val = score + card.lb_days * 6.0 + min(card.amount_yi / 10.0, 15.0)
        if card.code not in best or prio < best[card.code][0] or (
            prio == best[card.code][0] and rank_val > best[card.code][1]
        ):
            best[card.code] = (prio, rank_val, card, stage)

    for cl in clusters[:2]:
        ra = cluster_roles.get(cl.concept)
        if not ra:
            continue
        st = cluster_cycles[cl.concept].stage
        for c in ra.all_cards:
            _consider(c, st, source_boost=0)

    for t in themes[:4]:
        ra = theme_roles.get(t.concept)
        if not ra:
            continue
        st = theme_cycles[t.concept].stage
        for c in ra.all_cards:
            _consider(c, st, source_boost=1)

    positives = sorted([v for v in best.values() if v[2].role != "退潮/走弱警示"], key=lambda x: (x[0] // 10, -x[1]))
    alerts = sorted([v for v in best.values() if v[2].role == "退潮/走弱警示"], key=lambda x: (x[2].pct_chg, -x[2].amount_yi))
    return [(x[2], x[3]) for x in (positives[: max_items - 3] + alerts[:3])]


def run_daily_engine(
    trade_date: str,
    *,
    extra_watch_concepts: list[str] | None = None,
    save_outputs: bool = True,
) -> DailyEngineOutput:
    """对指定交易日执行每日复盘流水线并输出报告与前端数据。"""
    cycle_rules = load_cycle_rules()
    leader_rules = load_leader_rules()

    top_n_themes = int((cycle_rules.get("theme_radar", {}) or {}).get("top_n_themes", 8))
    clusters = detect_theme_clusters(trade_date, rules=cycle_rules)
    themes = detect_main_themes(
        trade_date, rules=cycle_rules, extra_watch_concepts=extra_watch_concepts, over_fetch=16
    )
    broad_refs = get_broad_sector_reference(trade_date, top_n=5)
    broad_refs["naming_clues"] = detect_naming_clues(trade_date)
    market_sentiment = analyze_market_sentiment(trade_date, themes=themes + clusters, rules=cycle_rules)

    intraday_ctx = IntradayContext(trade_date)
    clusters_cfg = cycle_rules.get("theme_clusters") or {}

    cluster_cycles: dict[str, ThemeCycleStatus] = {}
    cluster_roles: dict[str, ThemeRoleAnalysis] = {}
    active_clusters: list[ThemeSignal] = []
    for cl in clusters:
        c_cycle = classify_theme_cycle(cl.concept, cl.history, rules=cycle_rules)
        if _is_persistent_ebb(cl.concept, cl.history, c_cycle.stage, cycle_rules):
            continue
        active_clusters.append(cl)
        cluster_cycles[cl.concept] = c_cycle
        ccfg = clusters_cfg.get(cl.concept)
        if ccfg and cl.concept_tier in ("主线级", "板块效应"):
            c_ra = analyze_cluster_roles(
                trade_date,
                cl.concept,
                ccfg,
                theme_stage=c_cycle.stage,
                peak_lb_recent=cl.peak_lb_5d,
                rules=leader_rules,
            )
            attach_intraday_to_analysis(c_ra, intraday_ctx, theme_stage=c_cycle.stage)
            cluster_roles[cl.concept] = c_ra
    clusters = active_clusters

    raw_theme_scores = {t.concept: t.continuity_score for t in themes}
    watch_set = set(extra_watch_concepts or [])
    theme_cycles: dict[str, ThemeCycleStatus] = {}
    theme_roles: dict[str, ThemeRoleAnalysis] = {}
    active_themes: list[ThemeSignal] = []
    demoted_ebb_candidates: list[tuple[ThemeSignal, ThemeCycleStatus]] = []

    for t in themes:
        weak_alerts = detect_concept_weak_alerts(trade_date, t.concept, rules=leader_rules)
        ld_names = [a.name for a in weak_alerts if a.status == "跌停"]
        t_cycle = classify_theme_cycle(
            t.concept,
            t.history,
            core_weak_count=len(weak_alerts),
            core_limit_down_names=ld_names,
            rules=cycle_rules,
        )
        if _is_persistent_ebb(t.concept, t.history, t_cycle.stage, cycle_rules):
            continue
        if t_cycle.stage == "退潮期" and t.zt_count <= 4 and t.concept not in watch_set:
            demoted_ebb_candidates.append((t, t_cycle))
            continue
        active_themes.append(t)
        theme_cycles[t.concept] = t_cycle

    themes = active_themes[:top_n_themes]
    if watch_set:
        kept_names = {t.concept for t in themes}
        for t in active_themes[top_n_themes:]:
            if t.concept in watch_set and t.concept not in kept_names:
                themes.append(t)
                kept_names.add(t.concept)

    active_theme_scores = {t.concept: t.continuity_score for t in themes} or raw_theme_scores
    for t in themes:
        t_cycle = theme_cycles[t.concept]
        t_roles = analyze_theme_roles(
            trade_date,
            t.concept,
            theme_stage=t_cycle.stage,
            peak_lb_recent=t.peak_lb_5d,
            rules=leader_rules,
            active_theme_scores=active_theme_scores,
            merged_aliases=t.merged_aliases,
        )
        attach_intraday_to_analysis(t_roles, intraday_ctx, theme_stage=t_cycle.stage)
        theme_roles[t.concept] = t_roles

    # 结合成分股 1 分钟分时大盘共振分布与题材周期，细化 2.2 细分题材的「大盘关系」标签
    market_pcts = _load_market_pcts(trade_date)
    for cl in clusters:
        c_ra = cluster_roles.get(cl.concept)
        c_counts: dict[str, int] = {}
        if c_ra:
            for c in c_ra.all_cards:
                if c.intraday and c.intraday.has_data:
                    rt = str(c.intraday.index_resonance_tag or "")
                    if rt:
                        c_counts[rt] = c_counts.get(rt, 0) + 1
        cl.resonance_tag = classify_theme_resonance(
            cl.concept_tier,
            cl.zt_count,
            dt_count=cl.dt_count,
            promo_rate_pct=cl.promo_rate_pct,
            stage=cluster_cycles[cl.concept].stage,
            market_pcts=market_pcts,
            stock_res_counts=c_counts,
        )
    for t in themes:
        t_ra = theme_roles.get(t.concept)
        t_counts: dict[str, int] = {}
        if t_ra:
            for c in t_ra.all_cards:
                if c.intraday and c.intraday.has_data:
                    rt = str(c.intraday.index_resonance_tag or "")
                    if rt:
                        t_counts[rt] = t_counts.get(rt, 0) + 1
        t.resonance_tag = classify_theme_resonance(
            t.concept_tier,
            t.zt_count,
            dt_count=t.dt_count,
            promo_rate_pct=t.promo_rate_pct,
            stage=theme_cycles[t.concept].stage,
            market_pcts=market_pcts,
            stock_res_counts=t_counts,
        )

    active_names = {t.concept for t in themes}
    active_and_merged = set(active_names)
    for t in themes:
        active_and_merged.update(t.merged_aliases or [])
    ebb_mainlines: list[ThemeSignal] = []
    ebb_cycles: dict[str, ThemeCycleStatus] = {}
    ebb_roles: dict[str, ThemeRoleAnalysis] = {}
    seen_ebb: set[str] = set()

    for em, e_cycle in demoted_ebb_candidates:
        if em.concept in active_and_merged or em.concept in seen_ebb:
            continue
        seen_ebb.add(em.concept)
        ebb_mainlines.append(em)
        ebb_cycles[em.concept] = e_cycle
        e_ra = analyze_theme_roles(
            trade_date,
            em.concept,
            theme_stage=e_cycle.stage,
            peak_lb_recent=em.peak_lb_5d,
            rules=leader_rules,
            active_theme_scores=active_theme_scores,
            merged_aliases=em.merged_aliases,
        )
        attach_intraday_to_analysis(e_ra, intraday_ctx, theme_stage=e_cycle.stage)
        ebb_roles[em.concept] = e_ra

    for em in detect_recent_ebb_mainlines(
        trade_date, exclude_concepts=active_and_merged | seen_ebb, min_peak_zt=8, top_n=10
    ):
        if len(ebb_mainlines) >= 5:
            break
        if em.concept in active_and_merged or em.concept in seen_ebb:
            continue
        weak_alerts = detect_concept_weak_alerts(trade_date, em.concept, rules=leader_rules)
        ld_names = [a.name for a in weak_alerts if a.status == "跌停"]
        e_cycle = classify_theme_cycle(
            em.concept,
            em.history,
            core_weak_count=len(weak_alerts),
            core_limit_down_names=ld_names,
            rules=cycle_rules,
        )
        if _is_persistent_ebb(em.concept, em.history, e_cycle.stage, cycle_rules):
            continue
        seen_ebb.add(em.concept)
        ebb_mainlines.append(em)
        ebb_cycles[em.concept] = e_cycle
        e_ra = analyze_theme_roles(
            trade_date,
            em.concept,
            theme_stage=e_cycle.stage,
            peak_lb_recent=em.peak_lb_5d,
            rules=leader_rules,
            active_theme_scores=active_theme_scores,
        )
        attach_intraday_to_analysis(e_ra, intraday_ctx, theme_stage=e_cycle.stage)
        ebb_roles[em.concept] = e_ra

    sec3_covered = set(active_names)
    for t in themes:
        sec3_covered.update(t.merged_aliases or [])
    sec3_covered.update(em.concept for em in ebb_mainlines)
    emerging_candidates = detect_emerging_broad_candidates(
        trade_date, min_zt_count=4, top_n=6, exclude_concepts=sec3_covered
    )

    primary_cycle = theme_cycles.get(themes[0].concept) if themes else None
    primary_weak = len(theme_roles[themes[0].concept].weak_alerts) if themes else 0
    position_advice = advise_position(
        market_sentiment,
        primary_theme_cycle=primary_cycle,
        core_weak_alerts_count=primary_weak,
        rules=cycle_rules,
    )

    out_dir = RESULTS_DIR / "daily" / trade_date[:7] / trade_date
    report_path = out_dir / "review_report.md"
    data_json_path = out_dir / "review_data.json"
    data_js_path = out_dir / "review_data.js"
    candidates_csv = out_dir / "leader_candidates.csv"
    themes_csv = out_dir / "ladder_and_themes.csv"

    focus_cards = _collect_focus_cards(
        clusters=clusters,
        cluster_cycles=cluster_cycles,
        cluster_roles=cluster_roles,
        themes=themes,
        theme_cycles=theme_cycles,
        theme_roles=theme_roles,
    )

    if save_outputs:
        out_dir.mkdir(parents=True, exist_ok=True)
        md_text = render_daily_markdown(
            trade_date=trade_date,
            ms=market_sentiment,
            clusters=clusters,
            cluster_cycles=cluster_cycles,
            cluster_roles=cluster_roles,
            themes=themes,
            theme_cycles=theme_cycles,
            theme_roles=theme_roles,
            ebb_mainlines=ebb_mainlines,
            ebb_cycles=ebb_cycles,
            emerging_candidates=emerging_candidates,
            broad_refs=broad_refs,
            advice=position_advice,
            focus_cards=focus_cards,
            has_intraday=intraday_ctx.available,
        )
        report_path.write_text(md_text, encoding="utf-8")

        payload = build_daily_payload(
            trade_date=trade_date,
            ms=market_sentiment,
            clusters=clusters,
            cluster_cycles=cluster_cycles,
            cluster_roles=cluster_roles,
            themes=themes,
            theme_cycles=theme_cycles,
            theme_roles=theme_roles,
            ebb_mainlines=ebb_mainlines,
            ebb_cycles=ebb_cycles,
            ebb_roles=ebb_roles,
            emerging_candidates=emerging_candidates,
            broad_refs=broad_refs,
            advice=position_advice,
            intraday_ctx=intraday_ctx,
            watch_concepts=list(extra_watch_concepts or []),
        )
        compact_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        data_json_path.write_text(compact_json, encoding="utf-8")
        data_js_path.write_text(
            "window.__DAILY_REPORTS__ = window.__DAILY_REPORTS__ || {};\n"
            f"window.__DAILY_REPORTS__[{json.dumps(trade_date)}] = {compact_json};\n",
            encoding="utf-8",
        )
        update_daily_manifest()

        try:
            ui_codes = sorted(
                {
                    str(s["code"])
                    for lvl in (payload.get("ladder", {}).get("levels") or [])
                    for s in (lvl.get("stocks") or [])
                    if s.get("code")
                }
                | {
                    str(c["code"])
                    for sec in ((payload.get("themes") or []) + (payload.get("ebb_mainlines") or []))
                    for c in (sec.get("cards") or [])
                    if c.get("code")
                }
            )
            if ui_codes:
                update_ladder_stock_klines(
                    dt.date.fromisoformat(trade_date),
                    codes=ui_codes,
                    force=False,
                    logger=logging.getLogger(__name__),
                )
        except Exception as exc:
            logging.getLogger(__name__).warning("更新 %s 连板天梯与核心标的个股 K 线包失败: %s", trade_date, exc)

        theme_rows = []
        for rank_i, t in enumerate(themes, start=1):
            tc = theme_cycles[t.concept]
            theme_rows.append(
                {
                    "rank": rank_i,
                    "trade_date": trade_date,
                    "concept": t.concept,
                    "concept_tier": t.concept_tier,
                    "theme_stage": tc.stage,
                    "theme_sub_label": tc.sub_label,
                    "resonance": t.resonance_tag,
                    "continuity_score": t.continuity_score,
                    "zt_count": t.zt_count,
                    "core_zt_count": t.core_zt_count,
                    "purity_pct": t.purity_pct,
                    "constituent_count": t.constituent_count,
                    "zt_ratio_pct": t.zt_ratio_pct,
                    "max_lb": t.max_lb,
                    "multi_lb_count": t.multi_lb_count,
                    "zb_count": t.zb_count,
                    "dt_count": t.dt_count,
                    "promo_rate_pct": t.promo_rate_pct,
                    "zt_amount_yi": t.zt_amount_yi,
                    "active_days_5d": t.active_days_5d,
                    "merged_aliases": "|".join(t.merged_aliases),
                    "leader_sample": t.leader_sample,
                }
            )
        pd.DataFrame(theme_rows).to_csv(themes_csv, index=False, encoding="utf-8-sig")

        cand_rows = []
        for t in themes:
            ra = theme_roles[t.concept]
            tc = theme_cycles[t.concept]
            for card in ra.all_cards:
                ip = card.intraday
                cand_rows.append(
                    {
                        "trade_date": card.trade_date,
                        "concept": card.concept,
                        "theme_stage": tc.stage,
                        "role": card.role,
                        "code": card.code,
                        "name": card.name,
                        "primary_driver": card.primary_driver,
                        "status": card.status,
                        "lb_days": card.lb_days,
                        "pct_chg": card.pct_chg,
                        "amount_yi": card.amount_yi,
                        "float_mv_yi": card.float_mv_yi,
                        "turnover_pct": card.turnover_pct,
                        "first_seal_time": card.first_seal_time,
                        "sw3": card.sw3,
                        "sub_tags": "|".join(card.sub_tags),
                        "intraday_score": ip.intraday_score if (ip and ip.has_data) else None,
                        "intraday_pattern": ip.pattern if (ip and ip.has_data) else "",
                        "open_pct": ip.open_pct if (ip and ip.has_data) else None,
                        "above_vwap_ratio_pct": ip.above_vwap_ratio_pct if (ip and ip.has_data) else None,
                        "max_retrace_after_touch_pct": ip.max_retrace_after_touch_pct if (ip and ip.has_data) else None,
                        "index_resonance_tag": ip.index_resonance_tag if (ip and ip.has_data) else "",
                        "action_hint": card.action_hint,
                    }
                )
        pd.DataFrame(cand_rows).to_csv(candidates_csv, index=False, encoding="utf-8-sig")

    return DailyEngineOutput(
        trade_date=trade_date,
        market_sentiment=market_sentiment,
        clusters=clusters,
        cluster_cycles=cluster_cycles,
        cluster_roles=cluster_roles,
        themes=themes,
        theme_cycles=theme_cycles,
        theme_roles=theme_roles,
        ebb_mainlines=ebb_mainlines,
        ebb_cycles=ebb_cycles,
        emerging_candidates=emerging_candidates,
        broad_refs=broad_refs,
        position_advice=position_advice,
        report_path=report_path,
        data_json_path=data_json_path,
        candidates_csv_path=candidates_csv,
        themes_csv_path=themes_csv,
    )


def run_range_replay_report(
    start_date: str,
    end_date: str,
    *,
    focus_concept: str = "华为昇腾",
    save_daily_reports: bool = True,
) -> Path:
    """对历史区间批量运行核心引擎，生成每日复盘报告 + 专题区间对照验证报告。"""
    all_dates = list_available_theme_dates(up_to_date=end_date)
    target_dates = [d for d in all_dates if start_date <= d <= end_date]
    if not target_dates:
        raise ValueError(f"区间 {start_date} ~ {end_date} 内无可用数据")

    daily_outputs = [
        run_daily_engine(
            d,
            extra_watch_concepts=[focus_concept],
            save_outputs=save_daily_reports,
        )
        for d in target_dates
    ]

    md_text = build_range_replay_markdown(
        focus_concept=focus_concept,
        target_dates=target_dates,
        daily_outputs=daily_outputs,
    )
    out_path = RESULTS_DIR / "validation" / f"{target_dates[0]}_to_{target_dates[-1]}_{focus_concept}_engine_replay.md"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(md_text, encoding="utf-8")
    return out_path
