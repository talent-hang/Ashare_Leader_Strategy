"""每日 Markdown 盘后复盘报告与专题区间对照验证报告生成模块。"""

from __future__ import annotations

from typing import Any

import pandas as pd

from ..leader_selector import StockRoleCard, ThemeRoleAnalysis, analyze_theme_roles, detect_concept_weak_alerts
from ..position_advisor import PositionAdvice
from ..sentiment_cycle import MarketSentiment, ThemeCycleStatus, classify_theme_cycle
from ..theme_radar import ThemeSignal, get_theme_history


def _fmt_card_row(c: StockRoleCard) -> str:
    tags = "、".join(c.sub_tags) if c.sub_tags else "-"
    seal = f"{c.first_seal_time[:2]}:{c.first_seal_time[2:4]}" if len(c.first_seal_time) >= 4 else "-"
    ip = c.intraday
    pattern_s = (
        f"{ip.pattern}({ip.intraday_score:.0f}分)"
        if (ip and ip.has_data and ip.intraday_score is not None)
        else "-"
    )
    return (
        f"| {c.role} | {c.name} (`{c.code}`) | {c.status} | {c.lb_days}板 | "
        f"{c.pct_chg:+.2f}% | {c.amount_yi:.1f}亿 | {c.float_mv_yi:.0f}亿 | {seal} | {pattern_s} | {tags} |"
    )


def render_daily_markdown(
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
    emerging_candidates: list[dict[str, Any]],
    broad_refs: dict[str, pd.DataFrame],
    advice: PositionAdvice,
    focus_cards: list[tuple[StockRoleCard, str]],
    has_intraday: bool,
) -> str:
    m = ms.metrics
    first_p_s = f"{m['prev_zt_first_avg_pct']:+.2f}%" if m.get("prev_zt_first_avg_pct") is not None else "-"
    high_p_s = f"{m['prev_zt_high_avg_pct']:+.2f}%" if m.get("prev_zt_high_avg_pct") is not None else "-"
    sev_cnt = m.get("prev_zt_severe_loss_count")
    sev_s = f" ｜ 重伤大面(≤-7%) `{sev_cnt}` 家" if sev_cnt is not None else ""
    lines: list[str] = [
        f"# A 股短线龙头战法盘后复盘报告（{trade_date}）",
        "",
        "## 一、大盘情绪温度与仓位纪律",
        "",
        f"- **大盘温度档位**：**{ms.stage}**（情绪温度：**{ms.score} / 100**）",
        f"- **大盘与量能**：上证 `{m['sh_pct_chg']:+.2f}%` ｜ 创业板 `{m['cyb_pct_chg']:+.2f}%` ｜ 两市成交 `{m['sh_sz_amount_yi']:.0f} 亿`（环比 `{m['amount_delta_pct']:+.1f}%`）",
        f"- **涨跌停生态**：涨停 `{m['zt_count']}` ｜ 炸板 `{m['zb_count']}`（炸板率 `{m['zb_rate_pct']:.1f}%`）｜ 跌停 `{m['dt_count']}` ｜ 最高连板 `{m['max_lb']} 板`（连板 `{m['multi_lb_count']}` 家）",
        f"- **赚钱与延续性**：昨涨停今日均溢价 `{m['prev_zt_avg_pct']:+.2f}%`（首板 `{first_p_s}` / 连板高标 `{high_p_s}`）｜ 一进二晋级率 `{m['promo_rate_1to2_pct']:.1f}%` ｜ 高位连板晋级率 `{m['promo_rate_high_pct']:.1f}%`{sev_s}",
        f"- **仓位与风控建议**：总仓位上限 **`{advice.max_total_position_pct}%`** ｜ 单票上限 **`{advice.max_single_position_pct}%`** ｜ 策略姿态：**{advice.stance}**",
        f"  - 优先角色：{'、'.join(advice.allowed_roles)}",
        f"  - 禁忌提醒：{advice.avoid_warning}",
    ]
    for r in ms.reasons:
        lines.append(f"- **情绪诊断**：{r}")
    for ov in advice.risk_overrides:
        lines.append(f"- **风控修正**：{ov}")

    if clusters:
        lines.extend(
            [
                "",
                "## 二、主线方向识别（大主线题材簇 + 精准细分题材 + 行业辅助参考）",
                "",
                "### 2.1 大主线题材簇（泛板块聚合，防细分拆散）",
                "",
                "| 大主线簇 | 分级 | 周期阶段 | 大盘关系 | 涨停家数 | 高度/连板 | 炸/跌 | 昨晋级率 | 涨停额 | 梯队代表 |",
                "| --- | --- | --- | --- | ---: | --- | --- | ---: | ---: | --- |",
            ]
        )
        for cl in clusters:
            cc = cluster_cycles[cl.concept]
            promo_s = f"{cl.promo_rate_pct:.1f}%" if cl.promo_rate_pct is not None else "-"
            lines.append(
                f"| **{cl.concept}** | {cl.concept_tier} | **{cc.stage}**（{cc.sub_label}） | "
                f"{cl.resonance_tag} | {cl.zt_count} | {cl.max_lb}板 ({cl.multi_lb_count}) | "
                f"{cl.zb_count}/{cl.dt_count} | {promo_s} | {cl.zt_amount_yi:.1f}亿 | {cl.leader_sample} |"
            )
    else:
        lines.extend(["", "## 二、主线题材识别与单主线生命周期"])

    lines.extend(
        [
            "",
            "### 2.2 精准细分题材主线（已隔离大行业/泛概念）",
            "",
            "| 排名 | 精准细分题材 | 分级 | 主线周期阶段 | 大盘关系 | 涨停/总数(密度) | 连板高度(家数) | 炸/跌 | 昨晋级率 | 5日活跃 | 前排代表 |",
            "| ---: | --- | --- | --- | --- | --- | --- | --- | ---: | ---: | --- |",
        ]
    )
    for idx_i, t in enumerate(themes, start=1):
        tc = theme_cycles[t.concept]
        cons_s = str(t.constituent_count) if t.constituent_count is not None else "?"
        ratio_s = f"{t.zt_ratio_pct:.1f}%" if t.zt_ratio_pct is not None else "-"
        promo_s = f"{t.promo_rate_pct:.1f}%" if t.promo_rate_pct is not None else "-"
        purity_s = f"·纯度{t.purity_pct:.0f}%" if t.purity_pct is not None else ""
        alias_s = f" (合并:{'/'.join(t.merged_aliases[:2])})" if t.merged_aliases else ""
        lines.append(
            f"| {idx_i} | **{t.concept}**{alias_s} | {t.concept_tier}{purity_s} | **{tc.stage}**（{tc.sub_label}） | "
            f"{t.resonance_tag} | {t.zt_count}/{cons_s} ({ratio_s}) | {t.max_lb}板 ({t.multi_lb_count}) | "
            f"{t.zb_count}/{t.dt_count} | {promo_s} | {t.active_days_5d}天 | {t.leader_sample} |"
        )

    if ebb_mainlines:
        lines.extend(
            [
                "",
                "### 2.3 老主线退潮跟踪与二波观察",
                "",
                "| 老主线 | 近10日峰值 | 涨停/总数(密度) | 炸/跌 | 当前判定 | 前排活口 / 观察要点 |",
                "| --- | ---: | ---: | --- | --- | --- |",
            ]
        )
        for em in ebb_mainlines:
            ec = ebb_cycles[em.concept]
            cons_s = str(em.constituent_count) if em.constituent_count is not None else "?"
            ratio_s = f" ({em.zt_ratio_pct:.1f}%)" if em.zt_ratio_pct is not None else ""
            lines.append(
                f"| **{em.concept}** | {em.peak_zt_10d}涨停 | {em.zt_count}/{cons_s}{ratio_s} | {em.zb_count}/{em.dt_count} | "
                f"**{ec.stage}**（{ec.sub_label}） | {em.leader_sample or '无涨停活口，观察老龙/中军企稳反包'} |"
            )

    broad_df = broad_refs.get("broad_concepts", pd.DataFrame())
    ind_df = broad_refs.get("industries", pd.DataFrame())
    naming_clues = broad_refs.get("naming_clues") or []
    if not broad_df.empty or not ind_df.empty or emerging_candidates or naming_clues:
        lines.extend(["", "### 2.4 大类赛道 / 申万行业参考 & 潜力新题材提示", ""])
        if not broad_df.empty:
            b_items = [
                f"{r['concept']}({int(r['zt_count'])}涨停/{int(r['max_lb'])}板)"
                for _, r in broad_df.iterrows()
            ]
            lines.append(f"- **大类泛赛道**：{' ｜ '.join(b_items)}")
        if not ind_df.empty:
            i_items = [
                f"{r['industry']}({int(r['zt_count'])}涨停/{int(r['max_lb'])}板)"
                for _, r in ind_df.iterrows()
            ]
            lines.append(f"- **申万二级行业**：{' ｜ '.join(i_items)}")
        if emerging_candidates:
            e_items = [
                f"**{e['concept']}**({e['zt_count']}/{e['constituent_count'] or '?'}家/{e['max_lb']}板：{e.get('stocks_text') or e['leader_sample']})"
                for e in emerging_candidates
            ]
            lines.append(
                f"- **潜力新题材白名单建议**（未入上述主线/老主线但当日活跃，可按需加入 `collector.yaml` whitelist 或 `theme_overrides.yaml`）：{' ； '.join(e_items)}"
            )
        if naming_clues:
            n_items = [
                f"含「**{c['char']}**」字涨停 {c['zt_count']} 只（跨 {c['industry_count']} 行业：{c['stocks_text']}）"
                for c in naming_clues
            ]
            lines.append(
                f"- **跨行业命名/暗线嗅探**（未匹配已有虚拟题材，供提前发现生肖/字根/谐音抱团）：{' ； '.join(n_items)}"
            )

    lines.extend(["", "## 三、核心主线角色拆解（含分时形态与主驱动标注）", ""])
    shown_sections: list[tuple[str, ThemeCycleStatus, ThemeRoleAnalysis]] = []
    for cl in clusters[:1]:
        if cl.concept in cluster_roles:
            shown_sections.append((f"{cl.concept}（主线簇）", cluster_cycles[cl.concept], cluster_roles[cl.concept]))
    for t in themes[:5]:
        shown_sections.append((t.concept, theme_cycles[t.concept], theme_roles[t.concept]))

    for sec_title, tc, ra in shown_sections:
        lines.append(f"### {sec_title} — {tc.stage}（{tc.sub_label}）")
        for r in tc.reasons:
            lines.append(f"- {r}")
        lines.append("")
        cards = ra.all_cards
        if not cards:
            lines.append("> 当日无满足角色标准的涨停或核心预警标的。")
            lines.append("")
            continue
        lines.append("| 角色定位 | 标的 | 状态 | 连板 | 涨跌幅 | 成交额 | 流通市值 | 首封 | 分时形态(评分) | 特征标签 |")
        lines.append("| --- | --- | --- | ---: | ---: | ---: | ---: | --- | --- | --- |")
        for c in cards:
            lines.append(_fmt_card_row(c))
        lines.append("")

    lines.extend(["## 四、重点核心个股 1 分钟分时复盘画像", ""])
    if not has_intraday:
        lines.append("> 当日尚未采集阶段二 1 分钟分时数据（运行 `--stage 2` 后可解锁完整分时盘口画像）。")
        lines.append("")
    elif focus_cards:
        lines.extend(
            [
                "| 标的 | 所属主线 | 角色 | 分时分 | 分时形态 | 开盘% → 收盘% (日内最低%) | 均线占比 | 触板回撤 | 早盘3分成交(占比) | 大盘分时共振 |",
                "| --- | --- | --- | ---: | --- | --- | ---: | ---: | --- | --- |",
            ]
        )
        for card, _st in focus_cards:
            ip = card.intraday
            if not ip or not ip.has_data:
                continue
            score_s = f"**{ip.intraday_score:.0f}**" if ip.intraday_score is not None else "-"
            ohlc_s = f"{ip.open_pct:+.1f}% → {ip.close_pct:+.1f}% ({ip.low_pct:+.1f}%)"
            vwap_s = f"{ip.above_vwap_ratio_pct:.0f}%" if ip.above_vwap_ratio_pct is not None else "-"
            ret_s = f"{ip.max_retrace_after_touch_pct:+.1f}%" if ip.max_retrace_after_touch_pct is not None else "-"
            o3_s = f"{ip.open_3m_amount_yi:.1f}亿({ip.open_3m_ratio_pct:.0f}%)" if ip.open_3m_amount_yi is not None else "-"
            res_s = ip.index_resonance_tag
            if ip.index_move_during_pullup_pct is not None:
                res_s = f"{res_s}({ip.index_move_during_pullup_pct:+.2f}%)"
            lines.append(
                f"| **{card.name}** (`{card.code}`) | {card.concept} | {card.role} | {score_s} | "
                f"{ip.pattern} | {ohlc_s} | {vwap_s} | {ret_s} | {o3_s} | {res_s} |"
            )
        lines.append("")

    return "\n".join(lines)


def build_range_replay_markdown(
    *,
    focus_concept: str,
    target_dates: list[str],
    daily_outputs: list[Any],
) -> str:
    """渲染历史区间回放对照验证 Markdown 报告。"""
    lines: list[str] = [
        f"# 核心引擎区间回放与「{focus_concept}」全周期验证报告（{target_dates[0]} ~ {target_dates[-1]}）",
        "",
        "## 一、全市场情绪周期 & 每日自动识别主线总览",
        "",
        "| 日期 | 全市场情绪阶段 | 温度 | 仓位上限 | 涨停/炸板/跌停 | 最高板 | 昨涨停溢价 | 一进二 | 引擎自动识别 Top 3 主线（含阶段） |",
        "| --- | --- | ---: | ---: | --- | ---: | ---: | ---: | --- |",
    ]

    for out in daily_outputs:
        m = out.market_sentiment.metrics
        top3 = [
            f"**{t.concept}**[{out.theme_cycles[t.concept].stage}/{t.zt_count}涨停]"
            for t in out.themes[:3]
        ]
        lines.append(
            f"| {out.trade_date} | **{out.market_sentiment.stage}** | {out.market_sentiment.score:.0f} | "
            f"{out.position_advice.max_total_position_pct}% | "
            f"{m['zt_count']}/{m['zb_count']}/{m['dt_count']} | {m['max_lb']}板 | "
            f"{m['prev_zt_avg_pct']:+.2f}% | {m['promo_rate_1to2_pct']:.1f}% | {'；'.join(top3)} |"
        )

    lines.extend(
        [
            "",
            f"## 二、引擎自动追踪「{focus_concept}」逐日五阶段生命周期与四类角色拆解",
            "",
            "| 日期 | 涨停(密度) | 高度/连板 | 炸/跌 | 引擎判定阶段（细分标签） | 空间总龙头 | 趋势中军 | 日内先锋 / 补涨龙 | 退潮/大面警示 |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
    )

    for out in daily_outputs:
        d = out.trade_date
        t_sig = next((t for t in out.themes if t.concept == focus_concept), None)
        if t_sig is None:
            hist = get_theme_history(focus_concept, d, lookback_days=10)
            weak = detect_concept_weak_alerts(d, focus_concept)
            tc = classify_theme_cycle(
                focus_concept,
                hist,
                core_weak_count=len(weak),
                core_limit_down_names=[a.name for a in weak if a.status == "跌停"],
            )
            ra = analyze_theme_roles(d, focus_concept, theme_stage=tc.stage)
            zt_s = "0"
            lb_s = "0板/0"
            zb_dt_s = f"0/{len([a for a in weak if a.status == '跌停'])}"
        else:
            tc = out.theme_cycles[focus_concept]
            ra = out.theme_roles[focus_concept]
            ratio_s = f"({t_sig.zt_ratio_pct:.1f}%)" if t_sig.zt_ratio_pct is not None else ""
            zt_s = f"{t_sig.zt_count}{ratio_s}"
            lb_s = f"{t_sig.max_lb}板/{t_sig.multi_lb_count}"
            zb_dt_s = f"{t_sig.zb_count}/{t_sig.dt_count}"

        sl_s = "、".join(f"{c.name}({c.lb_days}板)" for c in ra.space_leaders) or "-"
        tp_s = "、".join(f"{c.name}({c.amount_yi:.0f}亿/{c.pct_chg:+.1f}%)" for c in ra.trend_pillars) or "-"
        pc_list = [f"先锋:{c.name}" for c in ra.intraday_pioneers[:2]] + [
            f"补涨:{c.name}({c.lb_days}板)" for c in ra.catchup_leaders[:2]
        ]
        pc_s = "；".join(pc_list) or "-"
        wa_s = "、".join(f"{c.name}({c.pct_chg:+.1f}%)" for c in ra.weak_alerts[:3]) or "-"

        lines.append(
            f"| {d} | {zt_s} | {lb_s} | {zb_dt_s} | "
            f"**{tc.stage}**（{tc.sub_label}） | {sl_s} | {tp_s} | {pc_s} | {wa_s} |"
        )

    return "\n".join(lines)
