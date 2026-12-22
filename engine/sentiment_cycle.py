"""双层情绪周期识别引擎：
1) 全市场情绪周期（冰点/启动/发酵/高潮/分化/退潮/混沌轮动）——决定总仓位与攻防节奏；
2) 单一主线题材生命周期（启动期/发酵期/高潮期/分化期/退潮期）——决定板块内选股与角色操作。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from .paths import MARKET_STATS_PATH, load_cycle_rules
from .theme_radar import ThemeSignal


@dataclass
class MarketSentiment:
    trade_date: str
    stage: str
    score: float
    metrics: dict[str, Any]
    reasons: list[str] = field(default_factory=list)


@dataclass
class ThemeCycleStatus:
    trade_date: str
    concept: str
    stage: str
    sub_label: str
    reasons: list[str] = field(default_factory=list)


def _clamp(val: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, val))


def analyze_market_sentiment(
    trade_date: str,
    *,
    themes: list[ThemeSignal] | None = None,
    rules: dict[str, Any] | None = None,
) -> MarketSentiment:
    """判定指定交易日的全市场情绪得分（0~100）与全市场周期阶段。"""
    cfg = (rules or load_cycle_rules()).get("market_cycle", {})
    stats_path = MARKET_STATS_PATH
    if not stats_path.exists():
        raise FileNotFoundError(f"未找到每日市场情绪序列: {stats_path}")

    df = pd.read_parquet(stats_path).sort_values("trade_date").reset_index(drop=True)
    # 过滤掉尚无涨停池数据的早期空行
    valid_df = df[df["zt_count"] > 0].reset_index(drop=True)
    sub = valid_df[valid_df["trade_date"] <= trade_date]
    if sub.empty or sub.iloc[-1]["trade_date"] != trade_date:
        raise ValueError(f"daily_market_stats 中缺少 {trade_date} 的有效涨跌停生态数据")

    cur = sub.iloc[-1]
    prev1 = sub.iloc[-2] if len(sub) >= 2 else None
    prev2 = sub.iloc[-3] if len(sub) >= 3 else None

    zt = int(cur["zt_count"])
    zb = int(cur["zb_count"])
    zb_rate = float(cur["zb_rate_pct"])
    dt_cnt = int(cur["dt_count"])
    max_lb = int(cur["max_lb"])
    multi_lb = int(cur["multi_lb_count"])
    prev_zt_avg = float(cur["prev_zt_avg_pct"]) if pd.notna(cur["prev_zt_avg_pct"]) else 0.0
    promo_1to2 = float(cur["promo_rate_1to2_pct"]) if pd.notna(cur["promo_rate_1to2_pct"]) else 0.0
    promo_high = float(cur["promo_rate_high_pct"]) if pd.notna(cur["promo_rate_high_pct"]) else 0.0
    amount_yi = float(cur["sh_sz_amount_yi"]) if pd.notna(cur["sh_sz_amount_yi"]) else 0.0
    sh_pct = float(cur["sh_pct_chg"]) if pd.notna(cur["sh_pct_chg"]) else 0.0
    cyb_pct = float(cur["cyb_pct_chg"]) if pd.notna(cur["cyb_pct_chg"]) else 0.0
    csi1000_pct = (
        round(float(cur["csi1000_pct_chg"]), 2)
        if ("csi1000_pct_chg" in cur.index and pd.notna(cur["csi1000_pct_chg"]))
        else None
    )
    small_cap_pct = (
        round(float(cur["small_cap_pct_chg"]), 2)
        if ("small_cap_pct_chg" in cur.index and pd.notna(cur["small_cap_pct_chg"]))
        else None
    )

    # 与前一日对比的变化量
    prev1_dt = int(prev1["dt_count"]) if prev1 is not None else 0
    prev1_zt = int(prev1["zt_count"]) if prev1 is not None else zt
    prev1_lb = int(prev1["max_lb"]) if prev1 is not None else max_lb
    prev1_avg = float(prev1["prev_zt_avg_pct"]) if (prev1 is not None and pd.notna(prev1["prev_zt_avg_pct"])) else 0.0
    prev1_amt = float(prev1["sh_sz_amount_yi"]) if (prev1 is not None and pd.notna(prev1["sh_sz_amount_yi"])) else amount_yi
    prev2_dt = int(prev2["dt_count"]) if prev2 is not None else 0

    amt_delta_pct = round((amount_yi / prev1_amt - 1) * 100.0, 2) if prev1_amt > 0 else 0.0
    amt_delta_yi = round(amount_yi - prev1_amt, 1) if prev1 is not None else 0.0

    up_count = int(cur["up_count"]) if ("up_count" in cur.index and pd.notna(cur["up_count"])) else None
    down_count = int(cur["down_count"]) if ("down_count" in cur.index and pd.notna(cur["down_count"])) else None
    flat_count = int(cur["flat_count"]) if ("flat_count" in cur.index and pd.notna(cur["flat_count"])) else None
    market_median_pct = (
        round(float(cur["market_median_pct"]), 2)
        if ("market_median_pct" in cur.index and pd.notna(cur["market_median_pct"]))
        else None
    )
    market_avg_pct = (
        round(float(cur["market_avg_pct"]), 2)
        if ("market_avg_pct" in cur.index and pd.notna(cur["market_avg_pct"]))
        else None
    )
    return_dist: list[dict[str, Any]] = []
    dist_spec = [
        ("dist_zt", "涨停", "up"),
        ("dist_gt7", ">7%", "up"),
        ("dist_5_7", "5-7%", "up"),
        ("dist_3_5", "3-5%", "up"),
        ("dist_0_3", "0-3%", "up"),
        ("dist_flat", "平", "flat"),
        ("dist_n0_3", "0~-3", "down"),
        ("dist_n3_5", "-3~-5", "down"),
        ("dist_n5_7", "-5~-7", "down"),
        ("dist_lt_n7", "<-7%", "down"),
        ("dist_dt", "跌停", "down"),
    ]
    if "dist_0_3" in cur.index and pd.notna(cur["dist_0_3"]):
        for col, lbl, kind in dist_spec:
            val = int(cur[col]) if (col in cur.index and pd.notna(cur[col])) else 0
            return_dist.append({"label": lbl, "count": val, "kind": kind})

    # 综合情绪温度打分（0~100，可解释加权）
    score_zt = _clamp((zt / 120.0) * 28.0, 0, 28)
    score_lb = _clamp((max_lb / 7.0) * 14.0 + (multi_lb / 25.0) * 8.0, 0, 22)
    score_premium = _clamp(((prev_zt_avg + 3.0) / 9.0) * 22.0, 0, 22)
    score_promo = _clamp((promo_1to2 / 35.0) * 14.0 + (promo_high / 50.0) * 6.0, 0, 20)
    score_zb = _clamp(((45.0 - zb_rate) / 35.0) * 8.0, 0, 8)
    penalty_dt = _clamp(dt_cnt * 0.75, 0, 35)
    score = round(_clamp(score_zt + score_lb + score_premium + score_promo + score_zb - penalty_dt), 1)

    has_strong_mainline = False
    if themes:
        # 需存在今日本身仍处于主线级/板块效应且未衰退的持续主线（防分化/退潮余温误判为发酵期）
        has_strong_mainline = any(
            t.concept_tier in ("主线级", "板块效应")
            and t.active_days_5d >= 2
            and t.zt_count >= max(6, int(t.peak_zt_5d * 0.45))
            for t in themes
        )

    reasons: list[str] = []
    # 全市场 7 阶段状态机判定（优先捕获极端亏钱/冰点/高潮，再判启动/发酵/分化/混沌）
    ebb_cfg = cfg.get("ebb", {})
    climax_cfg = cfg.get("climax", {})
    ice_cfg = cfg.get("ice_point", {})
    div_cfg = cfg.get("divergence", {})
    chaos_cfg = cfg.get("chaos", {})

    lb_collapsed = prev1 is not None and prev1_lb >= 5 and max_lb <= prev1_lb - 2

    # 1. 强退潮期：跌停潮爆发 + 昨涨停负溢价或高标断板腰斩
    if (
        (dt_cnt >= int(ebb_cfg.get("min_dt_count", 20)) and (prev_zt_avg <= float(ebb_cfg.get("max_prev_zt_avg_pct", -1.5)) or lb_collapsed))
        or (dt_cnt >= 35 and prev_zt_avg < 0)
    ):
        stage = "退潮期"
        reasons.append(f"跌停家数高达 {dt_cnt} 家，亏钱效应大面积蔓延")
        if prev_zt_avg <= 0:
            reasons.append(f"昨日涨停今日均溢价跌至 {prev_zt_avg:+.2f}%，接力全面负反馈")
        if lb_collapsed:
            reasons.append(f"最高连板高度从昨日 {prev1_lb} 板骤降至 {max_lb} 板，空间压制明显")

    # 2. 情绪冰点期：前日刚大面退潮或今日跌停多+缩量+溢价极低，或者极致地量企稳（跌停骤降）
    elif (
        (dt_cnt >= int(ice_cfg.get("min_dt_count", 25)) and prev_zt_avg <= float(ice_cfg.get("max_prev_zt_avg_pct", -0.5)))
        or (prev1_dt >= 30 and dt_cnt >= 25 and zt <= 55)
    ):
        stage = "冰点期"
        reasons.append(f"跌停仍多 ({dt_cnt} 家) 且成交额 {amount_yi:.0f} 亿，市场处于冰点出清阶段")
        if prev_zt_avg > prev1_avg and prev_zt_avg > 0:
            reasons.append(f"昨日涨停溢价已从 {prev1_avg:+.2f}% 局部回暖至 {prev_zt_avg:+.2f}%，留意冰点转折先手")

    # 3. 高潮期：批量涨停潮 + 低炸板 + 高溢价 + 几乎无跌停
    elif (
        zt >= int(climax_cfg.get("min_zt_count", 110))
        and zb_rate <= float(climax_cfg.get("max_zb_rate_pct", 20.0))
        and dt_cnt <= 5
        and prev_zt_avg >= float(climax_cfg.get("min_prev_zt_avg_pct", 3.5))
    ):
        stage = "高潮期"
        reasons.append(f"全市场涨停 {zt} 家、炸板率仅 {zb_rate:.1f}%、跌停仅 {dt_cnt} 家，一致加速")
        reasons.append(f"昨日涨停均溢价高达 {prev_zt_avg:+.2f}%，连板家数 {multi_lb} 家，持筹盛宴但需防次日分歧")

    # 4. 启动期（冰点转折）：昨日或前日刚经历冰点/跌停潮（>=20家），今日跌停骤降（<=10家）且赚钱效应转正
    elif (
        (prev1_dt >= 20 or prev2_dt >= 30)
        and dt_cnt <= 10
        and prev_zt_avg >= 1.5
        and (zt > prev1_zt or promo_1to2 >= 20.0)
    ):
        stage = "启动期"
        reasons.append(f"跌停家数由前期高点 ({max(prev1_dt, prev2_dt)} 家) 骤降至 {dt_cnt} 家，亏钱效应出清")
        reasons.append(f"涨停回升至 {zt} 家，昨涨停溢价转正至 {prev_zt_avg:+.2f}%，进入冰点转折启动/修复窗口")

    # 5. 分化期：前一日涨停较多/强势，今日炸板率飙升或跌停抬头或晋级率骤降
    elif (
        zb_rate >= float(div_cfg.get("min_zb_rate_pct", 28.0))
        or dt_cnt >= int(div_cfg.get("min_dt_count", 10))
        or (prev1_zt >= 100 and zt < prev1_zt * 0.55)
    ):
        stage = "分化期"
        if zb_rate >= float(div_cfg.get("min_zb_rate_pct", 28.0)):
            reasons.append(f"炸板率升至 {zb_rate:.1f}%（炸板 {zb} 家），盘中分歧明显加大")
        if dt_cnt >= int(div_cfg.get("min_dt_count", 10)):
            reasons.append(f"跌停抬头至 {dt_cnt} 家，跟风杂毛开始掉队")
        if promo_1to2 <= float(div_cfg.get("max_promo_1to2_pct", 18.0)):
            reasons.append(f"一进二晋级率仅 {promo_1to2:.1f}%，资金明显去弱留强")

    # 6. 发酵期：存在持续主线 + 跌停极少 + 溢价与连板梯队健康
    elif (
        has_strong_mainline
        and dt_cnt <= 8
        and prev_zt_avg >= 1.0
        and (zt >= 60 or promo_1to2 >= 18.0 or max_lb >= 5)
    ):
        stage = "发酵期"
        reasons.append(f"主线题材具备持续性，全市场涨停 {zt} 家、跌停仅 {dt_cnt} 家、最高 {max_lb} 板")
        reasons.append(f"昨涨停均溢价 {prev_zt_avg:+.2f}%，高位连板晋级率 {promo_high:.1f}%，资金分歧转一致聚焦核心")

    # 7. 混沌轮动期：其余常态（无强持续主线或晋级率低）
    else:
        stage = "混沌轮动期"
        reasons.append(
            f"涨停 {zt} 家、跌停 {dt_cnt} 家、一进二晋级率 {promo_1to2:.1f}%，缺乏持续大主线引领"
        )
        if not has_strong_mainline:
            reasons.append("题材轮动偏快（电风扇特征），宜控制仓位防范一日游")

    metrics = {
        "sh_pct_chg": sh_pct,
        "cyb_pct_chg": cyb_pct,
        "csi1000_pct_chg": csi1000_pct,
        "small_cap_pct_chg": small_cap_pct,
        "sh_sz_amount_yi": amount_yi,
        "amount_delta_pct": amt_delta_pct,
        "amount_delta_yi": amt_delta_yi,
        "up_count": up_count,
        "down_count": down_count,
        "flat_count": flat_count,
        "market_median_pct": market_median_pct,
        "market_avg_pct": market_avg_pct,
        "return_dist": return_dist,
        "zt_count": zt,
        "zb_count": zb,
        "zb_rate_pct": zb_rate,
        "dt_count": dt_cnt,
        "max_lb": max_lb,
        "multi_lb_count": multi_lb,
        "prev_zt_avg_pct": prev_zt_avg,
        "promo_rate_1to2_pct": promo_1to2,
        "promo_rate_high_pct": promo_high,
    }
    return MarketSentiment(
        trade_date=trade_date,
        stage=stage,
        score=score,
        metrics=metrics,
        reasons=reasons,
    )


def classify_theme_cycle(
    concept_name: str,
    history_df: pd.DataFrame,
    *,
    core_weak_count: int = 0,
    core_limit_down_names: list[str] | None = None,
    rules: dict[str, Any] | None = None,
) -> ThemeCycleStatus:
    """判定单一细分主线的五阶段生命周期：启动期 / 发酵期 / 高潮期 / 分化期 / 退潮期（+ 观察期）。"""
    cfg = (rules or load_cycle_rules()).get("theme_cycle", {})
    if history_df.empty:
        return ThemeCycleStatus(
            trade_date="",
            concept=concept_name,
            stage="观察期",
            sub_label="数据不足",
            reasons=["缺少历史演变数据"],
        )

    hist = history_df.sort_values("trade_date").reset_index(drop=True)
    cur = hist.iloc[-1]
    trade_date = str(cur["trade_date"])

    zt = int(cur["zt_count"])
    ratio = float(cur["zt_ratio_pct"]) if pd.notna(cur.get("zt_ratio_pct")) else 0.0
    max_lb = int(cur["max_lb"])
    multi_lb = int(cur["multi_lb_count"])
    zb = int(cur["zb_count"])
    dt_cnt = int(cur["dt_count"])
    promo = float(cur["promo_rate_pct"]) if pd.notna(cur.get("promo_rate_pct")) else None
    amt_yi = float(cur["zt_amount_yi"])

    prev = hist.iloc[:-1]
    prev1 = prev.iloc[-1] if len(prev) >= 1 else None
    prev2 = prev.iloc[-2] if len(prev) >= 2 else None

    prev1_zt = int(prev1["zt_count"]) if prev1 is not None else 0
    prev2_zt = int(prev2["zt_count"]) if prev2 is not None else 0
    prev1_lb = int(prev1["max_lb"]) if prev1 is not None else 0

    prev5 = prev.tail(5)
    prev10 = prev.tail(10)
    peak_zt_prev5 = int(prev5["zt_count"].max()) if not prev5.empty else 0
    peak_zt_prev10 = int(prev10["zt_count"].max()) if not prev10.empty else 0
    peak_lb_prev5 = int(prev5["max_lb"].max()) if not prev5.empty else 0
    peak_lb_prev10 = int(prev10["max_lb"].max()) if not prev10.empty else 0

    # 此前主线是否已经经历过爆发（达到过板块效应/主线级）
    had_big_wave = peak_zt_prev10 >= 8
    # 计算连续处于低迷/分化后的天数
    low_days_tail = 0
    for _, r in hist.tail(4).iloc[::-1].iterrows():
        if int(r["zt_count"]) <= 4:
            low_days_tail += 1
        else:
            break

    ld_names = core_limit_down_names or []
    reasons: list[str] = []

    # 1. 启动期（冰点转折 / 首爆）
    # 1a) 先手试探：前2日几乎静默(<=1只)，今日核心首板点燃(2~6只)且非老周期退潮尾声
    if not had_big_wave and prev1_zt <= 1 and prev2_zt <= 1 and zt >= 2:
        stage = "启动期"
        sub = "冰点转折/先手点火" if zt < 8 else "放量首爆启动"
        reasons.append(f"前两日静默 ({prev2_zt}→{prev1_zt}只)，今日首现 {zt} 只涨停点火（最高 {max_lb} 板）")
        if amt_yi >= 30:
            reasons.append(f"涨停成交额达 {amt_yi:.1f} 亿，核心容量资金开始进场试错")

    # 1b) 启动大爆发：前1日仅先手点火(<=4只)，今日突然暴增至主线级且连板高度刚起步(<=2板)
    elif peak_zt_prev5 <= 4 and (zt >= 10 or ratio >= 10.0) and max_lb <= 2:
        stage = "启动期"
        sub = "共振爆发启动"
        reasons.append(f"由昨日先手 {prev1_zt} 只骤增至今日 {zt} 只涨停（涨停密度 {ratio:.1f}%），主线确立")
        if promo is not None and promo >= 50:
            reasons.append(f"昨日先手晋级率高达 {promo:.0f}%，真启动非一日游")

    # 1c) 渐进式启动：此前未爆发过（peak_zt_prev10 < 8），前日尚不足板块效应（<5只），今日首次放量突破板块效应（>=5只）且高度刚起（<=2板）
    elif not had_big_wave and prev1_zt < 5 and zt >= 5 and max_lb <= 2:
        stage = "启动期"
        sub = "催化试探/初具板块效应"
        reasons.append(f"由昨日 {prev1_zt} 只放量扩至今日 {zt} 只涨停（最高 {max_lb} 板），首次形成板块效应，进入启动试错窗口")

    # 1d) 新题材启动次日放量扩容（如 DeepSeek 概念 3→5→8 只、刚出 2 连板身位）：属于启动向发酵过渡的初级发酵期
    elif not had_big_wave and prev1_zt >= 4 and zt > prev1_zt and zt >= 7 and max_lb <= 3:
        stage = "发酵期"
        sub = "初级发酵/放量扩容"
        reasons.append(f"昨日初具板块效应 ({prev1_zt} 只) 后，今日继续放量扩容至 {zt} 只涨停（最高 {max_lb} 板），由启动转入初级发酵")

    # 2. 退潮期（亏钱效应蔓延）：曾经大爆发过，如今跌停/核心大面扩散，或梯队彻底归零、持续枯竭
    elif had_big_wave and (
        (zt == 0 and peak_zt_prev10 >= 8)
        or (zt <= 3 and (dt_cnt >= 1 or len(ld_names) >= 1 or core_weak_count >= 2) and low_days_tail >= 2)
        or (low_days_tail >= 3 and zt <= 3 and max_lb <= 2)
    ):
        stage = "退潮期"
        if dt_cnt >= 1 or ld_names or core_weak_count >= 2:
            sub = "第一波结束/核心补跌（观察后续是否孕育二波）"
        else:
            sub = "第一波结束/梯队消散（观察是否企稳开启二波）"
        reasons.append(f"较本轮峰值 ({peak_zt_prev10} 只涨停) 衰减至今日 {zt} 只，第一波主升板块效应已结束")
        if dt_cnt >= 1 or ld_names:
            who = f"（含 {', '.join(ld_names[:3])}）" if ld_names else ""
            reasons.append(f"板块内出现跌停 {dt_cnt} 家{who}，亏钱效应仍在释放")
        if core_weak_count >= 2:
            reasons.append(f"前期核心大票/中军出现 {core_weak_count} 只放量重挫，退潮确认")
        reasons.append("是否有第二波需观察后续交易日老总龙/中军能否缩量止跌并放量反包涨停")

    # 3. 发酵期（分歧转一致反包优先判断：昨日刚强分歧缩水，今日放量反包回流）
    elif (
        had_big_wave
        and prev1_zt <= 4
        and zt >= int(cfg.get("ferment_min_zt", 8))
        and zt >= max(prev1_zt * 2, 8)
    ):
        stage = "发酵期"
        sub = "分歧转一致/反包主升"
        reasons.append(f"昨日强分歧降至 {prev1_zt} 只后，今日强势反包至 {zt} 只涨停（密度 {ratio:.1f}%），最高 {max_lb} 板")
        if promo is not None:
            reasons.append(f"昨日活口今日晋级率 {promo:.1f}%，资金回流聚焦核心")

    # 4. 发酵期（启动次日梯队扩张：高度刚到 3~4 板且零炸板零跌停，属于健康发酵加速）
    elif (
        zt >= int(cfg.get("ferment_min_zt", 8))
        and 3 <= max_lb <= 4
        and zb <= 1
        and dt_cnt == 0
        and prev1_lb <= 2
    ):
        stage = "发酵期"
        sub = "梯队扩张/一致加速"
        reasons.append(f"启动后梯队顺利升级至 {max_lb} 板（连板 {multi_lb} 只、涨停 {zt} 只、密度 {ratio:.1f}%），零炸板零跌停")

    # 5. 高潮期（一致加速 / 高位冲顶）
    elif (
        (zt >= int(cfg.get("climax_min_zt", 12)) or ratio >= float(cfg.get("climax_min_ratio_pct", 12.0)))
        and max_lb >= 3
        and (multi_lb >= 5 or max_lb >= 5)
    ) or (max_lb >= 5 and zt >= 8 and multi_lb >= 4):
        stage = "高潮期"
        if zb >= 3 or dt_cnt >= 1:
            sub = "高潮末端/暗藏分歧"
            reasons.append(f"高度冲至 {max_lb} 板、仍有 {zt} 只涨停（连板 {multi_lb} 只），但炸板 {zb} 只/跌停 {dt_cnt} 只，警惕次日强分化")
        else:
            sub = "一致加速"
            reasons.append(f"批量涨停 {zt} 只（密度 {ratio:.1f}%）、连板 {multi_lb} 只、最高 {max_lb} 板，资金高度一致")

    # 6. 发酵期（其余连续扩展发酵：涨停>=6只、高度推进且无明显退潮衰退）
    elif zt >= 6 and (zt >= peak_zt_prev5 * 0.6 or max_lb > prev1_lb):
        stage = "发酵期"
        sub = "逻辑认可/梯队扩展"
        reasons.append(f"当日 {zt} 只涨停（密度 {ratio:.1f}%）、最高 {max_lb} 板、连板 {multi_lb} 只，逻辑获市场认可")

    # 5. 分化期（强弱分明 / 去弱留强）
    elif had_big_wave and zt < max(peak_zt_prev5, peak_zt_prev10) * (1.0 - float(cfg.get("diverge_drop_ratio", 0.45))):
        stage = "分化期"
        # 判断是首次分歧还是二次/持续分化
        if low_days_tail >= 2:
            sub = "二次分化/去弱留强"
        elif max_lb > prev1_lb and max_lb >= 4:
            sub = "首波强分歧/核心硬扛"
        else:
            sub = "强分化/高低切换"
        reasons.append(
            f"涨停数较近期峰值 ({max(peak_zt_prev5, peak_zt_prev10)} 只) 回落至 {zt} 只，跟风杂毛掉队"
        )
        if max_lb >= 3:
            reasons.append(f"高标仍有 {max_lb} 板活口支撑，重点去弱留强")
        elif peak_lb_prev5 >= 5 and max_lb <= 3:
            reasons.append(f"高标高度由前期 {peak_lb_prev5} 板降至 {max_lb} 板，资金开始向低位补涨切换")
        if dt_cnt >= 1 or core_weak_count >= 1:
            reasons.append(f"板块出现跌停 {dt_cnt} 只 / 核心大面 {core_weak_count} 只，谨防分化演变为退潮")

    else:
        stage = "观察期"
        sub = "支线试探" if zt >= 3 else "零星异动"
        reasons.append(f"当日 {zt} 只涨停（最高 {max_lb} 板），尚未形成持续主线级板块效应")

    return ThemeCycleStatus(
        trade_date=trade_date,
        concept=concept_name,
        stage=stage,
        sub_label=sub,
        reasons=reasons,
    )
