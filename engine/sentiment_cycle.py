"""双层情绪引擎：
1) 大盘情绪温度五档（冰点/低迷/活跃/火热/高潮）——直观刻画全局赚钱效应冷暖，决定总仓基线；
2) 单一主线题材生命周期（启动期/发酵期/高潮期/分化期/退潮期）——决定板块内选股与角色操作。
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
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


def compute_sentiment_score(cur: pd.Series, prev1: pd.Series | None = None) -> float:
    """计算单日综合情绪温度（0~100）：兼顾短线打板接力强度、全市场涨跌广度与连续跌停负反馈。"""
    zt = int(cur["zt_count"])
    zb_rate = float(cur["zb_rate_pct"])
    dt_cnt = int(cur["dt_count"])
    max_lb = int(cur["max_lb"])
    multi_lb = int(cur["multi_lb_count"])
    prev_zt_avg = float(cur["prev_zt_avg_pct"]) if pd.notna(cur.get("prev_zt_avg_pct")) else 0.0
    prev_zt_high = (
        float(cur["prev_zt_high_avg_pct"])
        if ("prev_zt_high_avg_pct" in cur.index and pd.notna(cur.get("prev_zt_high_avg_pct")))
        else None
    )
    severe_loss = (
        int(cur["prev_zt_severe_loss_count"])
        if ("prev_zt_severe_loss_count" in cur.index and pd.notna(cur.get("prev_zt_severe_loss_count")))
        else 0
    )
    promo_1to2 = float(cur["promo_rate_1to2_pct"]) if pd.notna(cur.get("promo_rate_1to2_pct")) else 0.0
    promo_high = float(cur["promo_rate_high_pct"]) if pd.notna(cur.get("promo_rate_high_pct")) else 0.0
    sh_pct = float(cur["sh_pct_chg"]) if pd.notna(cur.get("sh_pct_chg")) else 0.0
    cyb_pct = float(cur["cyb_pct_chg"]) if pd.notna(cur.get("cyb_pct_chg")) else 0.0
    prev1_dt = int(prev1["dt_count"]) if (prev1 is not None and pd.notna(prev1.get("dt_count"))) else 0

    up = float(cur["up_count"]) if ("up_count" in cur.index and pd.notna(cur.get("up_count"))) else None
    dn = float(cur["down_count"]) if ("down_count" in cur.index and pd.notna(cur.get("down_count"))) else None
    med = float(cur["market_median_pct"]) if ("market_median_pct" in cur.index and pd.notna(cur.get("market_median_pct"))) else None

    score_zt = _clamp((zt / 120.0) * 24.0, 0, 24)
    # 提高连板家数权重、适度压低单只空间龙独苗的权重，防梯队腰斩被独苗掩盖
    score_lb = _clamp((max_lb / 7.0) * 9.0 + (multi_lb / 25.0) * 11.0, 0, 20)
    # 昨涨停溢价兼顾高标 (>=2板) 真实接力反馈，避免少数高标亏损被大量首板稀释
    eff_prem = (0.55 * prev_zt_avg + 0.45 * prev_zt_high) if prev_zt_high is not None else prev_zt_avg
    score_premium = _clamp(((eff_prem + 3.0) / 9.0) * 18.0, 0, 18)
    score_promo = _clamp((promo_1to2 / 35.0) * 11.0 + (promo_high / 50.0) * 7.0, 0, 18)
    score_zb = _clamp(((45.0 - zb_rate) / 35.0) * 8.0, 0, 8)

    # 软饱和跌停惩罚：dt=10 约 -7.4，dt=20 约 -14.2，dt=40 约 -24.5，dt=60 约 -30.7，dt=80 约 -34.2
    # 避免线性截断导致 30+ 家跌停后全部砸到 0 分失真
    dt_curve = 38.0 * math.tanh(dt_cnt / 50.0)
    cont_dt_penalty = 3.0 if (prev1_dt >= 20 and dt_cnt >= 20) else 0.0
    severe_loss_penalty = 4.0 * math.tanh(max(0, severe_loss - 3) / 10.0)
    penalty_dt = _clamp(dt_curve + cont_dt_penalty + severe_loss_penalty, 0, 42.0)

    if up is not None and dn is not None and (up + dn) > 0 and med is not None:
        up_ratio = up / (up + dn)
        score_breadth = _clamp(((up_ratio - 0.25) / 0.55) * 7.0, 0, 7) + _clamp(((med + 0.5) / 3.0) * 5.0, 0, 5)
        breadth_penalty = _clamp((0.30 - up_ratio) * 22.0, 0, 5.5) + _clamp((-1.0 - med) * 2.2, 0, 5.5)
    else:
        avg_idx = (sh_pct + cyb_pct) / 2.0
        score_breadth = _clamp(((avg_idx + 1.0) / 3.5) * 8.0, 0, 8)
        breadth_penalty = _clamp((-1.5 - avg_idx) * 2.5, 0, 8)

    raw = score_zt + score_lb + score_premium + score_promo + score_zb + score_breadth - breadth_penalty - penalty_dt
    # 低分区间平滑压缩（raw >= 20 原值保留；raw < 20 单调映射至 (1, 20)，杜绝 0 分堆叠）
    if raw >= 20.0:
        final = _clamp(raw, 20.0, 100.0)
    else:
        final = 1.0 + 19.0 * math.exp((raw - 20.0) / 18.0)

    return round(final, 1)


def _rolling_pct_rank(hist_series: pd.Series | None, val: float | None) -> float | None:
    if hist_series is None or val is None:
        return None
    clean = pd.to_numeric(hist_series, errors="coerce").dropna()
    if len(clean) < 8:
        return None
    return round(float((clean <= val).mean()), 2)


def _classify_market_temperature(
    cur: pd.Series,
    prev1: pd.Series | None,
    *,
    score: float,
    prev1_score: float | None,
    consec_high_dt_days: int,
    has_strong_mainline: bool,
    cfg: dict[str, Any],
) -> tuple[str, list[str]]:
    """按连续情绪温度分 + 极端跌停安全阀判定大盘五档温度：冰点 / 低迷 / 活跃 / 火热 / 高潮。"""
    tiers = cfg.get("temperature_tiers", {}) or {}
    ice_max = float(tiers.get("ice_max_score", 20.0))
    slump_max = float(tiers.get("slump_max_score", 45.0))
    active_max = float(tiers.get("active_max_score", 70.0))
    hot_max = float(tiers.get("hot_max_score", 88.0))
    force_ice_dt = int(tiers.get("force_ice_dt_count", 35))
    cap_slump_dt = int(tiers.get("cap_slump_dt_count", 20))

    zt = int(cur["zt_count"])
    zb = int(cur["zb_count"])
    zb_rate = float(cur["zb_rate_pct"])
    dt_cnt = int(cur["dt_count"])
    max_lb = int(cur["max_lb"])
    multi_lb = int(cur["multi_lb_count"])
    prev_zt_avg = float(cur["prev_zt_avg_pct"]) if pd.notna(cur.get("prev_zt_avg_pct")) else 0.0
    promo_1to2 = float(cur["promo_rate_1to2_pct"]) if pd.notna(cur.get("promo_rate_1to2_pct")) else 0.0
    promo_high = float(cur["promo_rate_high_pct"]) if pd.notna(cur.get("promo_rate_high_pct")) else 0.0
    prev1_dt = int(prev1["dt_count"]) if prev1 is not None else 0
    prev1_lb = int(prev1["max_lb"]) if prev1 is not None else max_lb

    up_count = int(cur["up_count"]) if ("up_count" in cur.index and pd.notna(cur["up_count"])) else None
    down_count = int(cur["down_count"]) if ("down_count" in cur.index and pd.notna(cur["down_count"])) else None
    market_median_pct = (
        round(float(cur["market_median_pct"]), 2)
        if ("market_median_pct" in cur.index and pd.notna(cur["market_median_pct"]))
        else None
    )
    up_ratio = (
        (up_count / (up_count + down_count))
        if (up_count is not None and down_count is not None and (up_count + down_count) > 0)
        else None
    )

    # 1. 温度主分档
    if score < ice_max:
        stage = "冰点"
    elif score < slump_max:
        stage = "低迷"
    elif score < active_max:
        stage = "活跃"
    elif score < hot_max:
        stage = "火热"
    else:
        stage = "高潮"

    # 2. 极端跌停硬约束（避免跌停潮日仅凭历史溢价误落入偏暖档位）
    capped_note = ""
    if dt_cnt >= force_ice_dt and prev_zt_avg < 0 and stage != "冰点":
        stage = "冰点"
        capped_note = f"跌停高达 {dt_cnt} 家且昨涨停均溢价 {prev_zt_avg:+.2f}%，硬压至冰点"
    elif dt_cnt >= cap_slump_dt and stage in ("活跃", "火热", "高潮"):
        stage = "低迷"
        capped_note = f"跌停达 {dt_cnt} 家，温度档位封顶为低迷"

    # 3. 精简直观的诊断要点（直接回答“冷/热、在升温还是降温、强弱特征”）
    reasons: list[str] = []
    delta = (score - prev1_score) if prev1_score is not None else None
    if capped_note:
        reasons.append(capped_note)
    elif delta is not None and delta <= -25.0:
        if stage in ("冰点", "低迷"):
            tail_desc = f"进入{stage}急杀"
        else:
            tail_desc = f"高位降温回落至{stage}"
        reasons.append(
            f"温度单日骤降 {abs(delta):.1f} 分（{prev1_score:.1f}→{score:.1f} 分），跌停 {dt_cnt} 家、炸板率 {zb_rate:.1f}%，{tail_desc}"
        )
    elif delta is not None and delta >= 25.0:
        if stage == "低迷":
            tail_desc = "由冰点大幅修复至低迷"
        else:
            tail_desc = f"大幅升温至{stage}"
        reasons.append(
            f"温度单日飙升 {delta:.1f} 分（{prev1_score:.1f}→{score:.1f} 分），涨停 {zt} 家、跌停 {dt_cnt} 家，{tail_desc}"
        )
    elif stage == "冰点":
        if consec_high_dt_days >= 2:
            reasons.append(
                f"连续 {consec_high_dt_days} 日跌停超 {cap_slump_dt} 家（{prev1_dt}→{dt_cnt} 家），市场处于冰点防守区间"
            )
        else:
            reasons.append(f"跌停 {dt_cnt} 家、炸板率 {zb_rate:.1f}%（涨停仅 {zt} 家），市场处于冰点防守区间")
    elif stage == "低迷":
        dt_desc = f"跌停 {dt_cnt} 家" if dt_cnt > 5 else f"跌停仅 {dt_cnt} 家"
        if delta is not None and delta >= 8.0:
            reasons.append(f"温度较昨日回升 {delta:.1f} 分（{prev1_score:.1f}→{score:.1f} 分），涨停 {zt} 家、{dt_desc}，低迷弱修复")
        elif delta is not None and delta <= -8.0:
            reasons.append(f"温度较昨日回落 {abs(delta):.1f} 分（{prev1_score:.1f}→{score:.1f} 分），涨停 {zt} 家、{dt_desc}，情绪偏冷走弱")
        else:
            reasons.append(f"涨停 {zt} 家、炸板率 {zb_rate:.1f}%、{dt_desc}，整体氛围低迷偏弱")
    elif stage == "活跃":
        dt_desc = f"跌停仅 {dt_cnt} 家" if dt_cnt <= 5 else f"跌停 {dt_cnt} 家"
        lead_desc = "主线具备持续性，" if has_strong_mainline else ""
        if zb_rate >= 35.0:
            reasons.append(f"{lead_desc}涨停 {zt} 家、{dt_desc}，但炸板率偏高（{zb_rate:.1f}%，炸板 {zb} 家），活跃中分歧加大")
        else:
            reasons.append(f"{lead_desc}涨停 {zt} 家、{dt_desc}、最高 {max_lb} 板，赚钱效应活跃")
    elif stage == "火热":
        dt_desc = f"跌停仅 {dt_cnt} 家" if dt_cnt <= 5 else f"跌停 {dt_cnt} 家"
        reasons.append(f"涨停 {zt} 家、炸板率 {zb_rate:.1f}%、{dt_desc}、最高 {max_lb} 板（连板 {multi_lb} 家），做多情绪火热")
    else:
        reasons.append(f"全市场涨停 {zt} 家、炸板率仅 {zb_rate:.1f}%、跌停仅 {dt_cnt} 家，情绪全面高潮但需防次日分歧")

    # 补充广度、溢价与高度压制信号
    if up_ratio is not None and market_median_pct is not None:
        if up_ratio <= 0.25 or market_median_pct <= -1.5:
            reasons.append(f"全市场仅 {up_ratio * 100:.1f}% 个股上涨（中位数 {market_median_pct:+.2f}%），普跌特征明显")
        elif up_ratio >= 0.75 and market_median_pct >= 1.5:
            reasons.append(f"全市场 {up_ratio * 100:.1f}% 个股上涨（中位数 {market_median_pct:+.2f}%），普涨共振")

    if prev_zt_avg <= -0.5:
        reasons.append(f"昨日涨停今日均溢价跌至 {prev_zt_avg:+.2f}%，短线接力负反馈较重")
    elif stage in ("火热", "高潮") and prev_zt_avg >= 2.5:
        reasons.append(f"昨涨停均溢价达 {prev_zt_avg:+.2f}%，一进二晋级率 {promo_1to2:.1f}%，高位晋级率 {promo_high:.1f}%")
    elif stage == "活跃":
        reasons.append(f"昨涨停均溢价 {prev_zt_avg:+.2f}%，一进二晋级率 {promo_1to2:.1f}%，高位晋级率 {promo_high:.1f}%")

    if prev1 is not None and prev1_lb >= 5 and max_lb <= prev1_lb - 2:
        reasons.append(f"最高连板高度从昨日 {prev1_lb} 板骤降至 {max_lb} 板，空间压制明显")

    return stage, reasons


def analyze_market_sentiment(
    trade_date: str,
    *,
    themes: list[ThemeSignal] | None = None,
    rules: dict[str, Any] | None = None,
) -> MarketSentiment:
    """判定指定交易日的大盘情绪温度（0~100）与五档温度标签（冰点/低迷/活跃/火热/高潮）。"""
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

    prev_zt_first_avg = (
        round(float(cur["prev_zt_first_avg_pct"]), 2)
        if ("prev_zt_first_avg_pct" in cur.index and pd.notna(cur["prev_zt_first_avg_pct"]))
        else None
    )
    prev_zt_high_avg = (
        round(float(cur["prev_zt_high_avg_pct"]), 2)
        if ("prev_zt_high_avg_pct" in cur.index and pd.notna(cur["prev_zt_high_avg_pct"]))
        else None
    )
    prev_zt_severe_loss = (
        int(cur["prev_zt_severe_loss_count"])
        if ("prev_zt_severe_loss_count" in cur.index and pd.notna(cur["prev_zt_severe_loss_count"]))
        else None
    )

    # 近 20 日相对分位上下文（样本 >= 8 天时生效）
    hist20 = sub.iloc[:-1].tail(20)
    zt_pct20 = _rolling_pct_rank(hist20["zt_count"] if "zt_count" in hist20.columns else None, float(zt))
    dt_pct20 = _rolling_pct_rank(hist20["dt_count"] if "dt_count" in hist20.columns else None, float(dt_cnt))
    prem_pct20 = _rolling_pct_rank(hist20["prev_zt_avg_pct"] if "prev_zt_avg_pct" in hist20.columns else None, prev_zt_avg)

    # 综合情绪温度打分（0~100，兼顾短线打板、连板高标溢价与全市场广度）
    score = compute_sentiment_score(cur, prev1)
    prev1_score = compute_sentiment_score(prev1, prev2) if prev1 is not None else None

    cap_slump_dt = int((cfg.get("temperature_tiers", {}) or {}).get("cap_slump_dt_count", 20))
    consec_high_dt_days = 0
    for idx_k in range(len(sub) - 1, -1, -1):
        if int(sub.iloc[idx_k]["dt_count"]) >= cap_slump_dt:
            consec_high_dt_days += 1
        else:
            break

    has_strong_mainline = False
    if themes:
        has_strong_mainline = any(
            t.concept_tier in ("主线级", "板块效应")
            and t.active_days_5d >= 2
            and t.zt_count >= max(6, int(t.peak_zt_5d * 0.45))
            for t in themes
        )

    stage, reasons = _classify_market_temperature(
        cur,
        prev1,
        score=score,
        prev1_score=prev1_score,
        consec_high_dt_days=consec_high_dt_days,
        has_strong_mainline=has_strong_mainline,
        cfg=cfg,
    )

    # 补充高标 vs 首板溢价拆解与重伤大面提示
    if (
        prev_zt_first_avg is not None
        and prev_zt_high_avg is not None
        and (prev_zt_first_avg - prev_zt_high_avg) >= 2.0
        and prev_zt_high_avg < 0
    ):
        reasons.append(
            f"高低切换明显：昨日首板均溢价 {prev_zt_first_avg:+.2f}%，但连板高标均溢价仅 {prev_zt_high_avg:+.2f}%"
        )
    if prev_zt_severe_loss is not None and prev_zt_severe_loss >= 6:
        reasons.append(f"昨涨停今日重伤大面（≤-7%）达 {prev_zt_severe_loss} 只，高标/接力负反馈较重")

    # 补充量能广度、空间接力与领涨主线维度的分点诊断（精炼控制最多 3 条，清晰区分利好与利空）
    joined = "\n".join(reasons)
    if (
        len(reasons) < 3
        and prev1 is not None
        and (
            (zt >= prev1_zt * 1.4 and zt >= 45)
            or (up_count is not None and down_count is not None and (up_count + down_count) > 0 and market_median_pct is not None and prev_zt_avg > 0)
        )
        and "回暖" not in joined
        and "回升" not in joined
        and "飙升" not in joined
        and "普涨" not in joined
        and "昨涨停均溢价" not in joined
        and stage not in ("火热", "高潮")
    ):
        prem_split = (
            f"（首板 {prev_zt_first_avg:+.2f}% / 高标 {prev_zt_high_avg:+.2f}%）"
            if (prev_zt_first_avg is not None and prev_zt_high_avg is not None)
            else ""
        )
        breadth_part = ""
        if up_count is not None and down_count is not None and (up_count + down_count) > 0 and market_median_pct is not None:
            up_pct = up_count / (up_count + down_count) * 100.0
            breadth_part = f"（上涨 {up_pct:.1f}%、中位数 {market_median_pct:+.2f}%）"
        zt_part = f"涨停由昨日 {prev1_zt} 家增至 {zt} 家{breadth_part}，" if zt > prev1_zt else f"涨停 {zt} 家{breadth_part}，"
        reasons.append(f"情绪局部回暖：{zt_part}昨涨停均溢价 {prev_zt_avg:+.2f}%{prem_split}")

    joined = "\n".join(reasons)
    if len(reasons) < 3 and not any(k in joined for k in ("连板空间", "连板高度", "最高连板", "晋级率")):
        if prev1 is not None and prev1_lb >= 5 and max_lb <= 3:
            amt_s = f"、量能环比 {amt_delta_pct:+.1f}%" if abs(amt_delta_pct) >= 5.0 else ""
            reasons.append(
                f"连板空间由昨日 {prev1_lb} 板压缩至 {max_lb} 板（高位晋级率 {promo_high:.1f}%{amt_s}），高位接力承压"
            )
        else:
            reasons.append(
                f"连板高度 {max_lb} 板（连板 {multi_lb} 家、高位晋级率 {promo_high:.1f}%），一进二晋级率 {promo_1to2:.1f}%"
            )

    if len(reasons) < 3 and prev1 is not None and abs(amt_delta_pct) >= 8.0 and "量能" not in "\n".join(reasons) and "成交" not in "\n".join(reasons):
        reasons.append(
            f"两市成交 {amount_yi:.0f} 亿（环比 {amt_delta_pct:+.1f}%），{'放量承接活跃' if amt_delta_pct > 0 else '缩量博弈特征明显'}"
        )

    reasons = reasons[:3]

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
        "prev_zt_first_avg_pct": prev_zt_first_avg,
        "prev_zt_high_avg_pct": prev_zt_high_avg,
        "prev_zt_severe_loss_count": prev_zt_severe_loss,
        "promo_rate_1to2_pct": promo_1to2,
        "promo_rate_high_pct": promo_high,
        "zt_pct20": zt_pct20,
        "dt_pct20": dt_pct20,
        "prem_pct20": prem_pct20,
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
    cons_raw = cur.get("constituent_count")
    has_density = pd.notna(cons_raw) and float(cons_raw) > 0 and pd.notna(cur.get("zt_ratio_pct"))
    ratio = float(cur["zt_ratio_pct"]) if has_density else 0.0
    density_paren = f"（密度 {ratio:.1f}%）" if has_density else ""
    density_comma = f"、密度 {ratio:.1f}%" if has_density else ""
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
        reasons.append(f"由昨日先手 {prev1_zt} 只骤增至今日 {zt} 只涨停{density_paren}，主线确立")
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
        reasons.append(f"昨日强分歧降至 {prev1_zt} 只后，今日强势反包至 {zt} 只涨停{density_paren}，最高 {max_lb} 板")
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
        reasons.append(f"启动后梯队顺利升级至 {max_lb} 板（连板 {multi_lb} 只、涨停 {zt} 只{density_comma}），零炸板零跌停")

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
            reasons.append(f"批量涨停 {zt} 只{density_paren}、连板 {multi_lb} 只、最高 {max_lb} 板，资金高度一致")

    # 6. 发酵期（其余连续扩展发酵：涨停>=6只、高度推进且无明显退潮衰退）
    elif zt >= 6 and (zt >= peak_zt_prev5 * 0.6 or max_lb > prev1_lb):
        stage = "发酵期"
        sub = "逻辑认可/梯队扩展"
        reasons.append(f"当日 {zt} 只涨停{density_paren}、最高 {max_lb} 板、连板 {multi_lb} 只，逻辑获市场认可")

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
