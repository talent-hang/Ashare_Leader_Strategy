"""主线题材识别雷达（基于细分概念聚合的多日持续性、梯队完整度、涨停密度与大盘共振度）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from .collectors.taxonomy import (
    BROAD_CONCEPTS,
    CONCEPT_THS_ALIAS,
    _parse_hot_concepts_list,
    canonical_concept_name,
    get_theme_override_maps,
    get_virtual_theme_rules,
    is_tech_affinity_stock,
    is_valid_concept,
    load_concept_meta_map,
)
from .collectors.utils import normalize_code
from .paths import (
    DAILY_BOARDS_DIR,
    DAILY_THEMES_DIR,
    MARKET_STATS_PATH,
    load_collector_config,
    load_cycle_rules,
)


@dataclass
class ThemeSignal:
    trade_date: str
    concept: str
    concept_tier: str
    zt_count: int
    constituent_count: int | None
    zt_ratio_pct: float | None
    max_lb: int
    multi_lb_count: int
    zb_count: int
    dt_count: int
    prev_zt_count: int
    promo_rate_pct: float | None
    zt_amount_yi: float
    active_days_5d: int
    mainline_days_5d: int
    peak_zt_5d: int
    peak_zt_10d: int
    peak_lb_5d: int
    continuity_score: float
    resonance_tag: str
    leader_sample: str
    core_zt_count: int = 0
    purity_pct: float | None = None
    merged_aliases: list[str] = field(default_factory=list)
    history: pd.DataFrame = field(default_factory=pd.DataFrame, repr=False)


def list_available_theme_dates(up_to_date: str | None = None) -> list[str]:
    """列出本地已具备 hot_concepts.parquet 的升序交易日列表。"""
    themes_dir = DAILY_THEMES_DIR
    if not themes_dir.exists():
        return []
    dates: list[str] = []
    for p in sorted(themes_dir.iterdir()):
        if not p.is_dir():
            continue
        if len(p.name) != 10 or p.name[4] != "-":
            continue
        if up_to_date and p.name > up_to_date:
            continue
        if (p / "hot_concepts.parquet").exists():
            df = pd.read_parquet(p / "hot_concepts.parquet")
            if not df.empty:
                dates.append(p.name)
    return dates


def _load_hot_concepts_day(date_str: str) -> pd.DataFrame:
    path = DAILY_THEMES_DIR / date_str / "hot_concepts.parquet"
    if not path.exists():
        return pd.DataFrame()
    df = pd.read_parquet(path)
    if df.empty:
        return df
    df = df.copy()
    df["trade_date"] = date_str
    return df


def _resolve_constituent_count(concept_name: str, meta_map: dict[str, int]) -> int | None:
    if not meta_map:
        return None
    ths_key = CONCEPT_THS_ALIAS.get(concept_name, concept_name)
    val = meta_map.get(concept_name) or meta_map.get(ths_key)
    return int(val) if val else None


def get_theme_history(
    concept_name: str,
    trade_date: str,
    *,
    lookback_days: int = 10,
) -> pd.DataFrame:
    """获取指定细分概念截至 trade_date 近 lookback_days 个交易日的完整演变序列。"""
    avail = list_available_theme_dates(up_to_date=trade_date)
    window_dates = avail[-lookback_days:]
    meta_map = load_concept_meta_map()
    fallback_cons = _resolve_constituent_count(concept_name, meta_map)
    rows: list[dict[str, Any]] = []

    for d in window_dates:
        df = _load_hot_concepts_day(d)
        sub = df[df["concept"] == concept_name] if not df.empty else pd.DataFrame()
        if not sub.empty:
            r = sub.iloc[0]
            # 在非泛概念中的排名
            non_broad = df[~df["is_broad_concept"]].reset_index(drop=True)
            rank_idx = non_broad.index[non_broad["concept"] == concept_name].tolist()
            rank = int(rank_idx[0]) + 1 if rank_idx else None
            zt_v = int(r.get("zt_count", 0))
            cons_v = int(r["constituent_count"]) if pd.notna(r.get("constituent_count")) else fallback_cons
            ratio_v = (
                float(r["zt_ratio_pct"])
                if pd.notna(r.get("zt_ratio_pct"))
                else (round(zt_v / cons_v * 100.0, 2) if cons_v and cons_v > 0 else None)
            )
            rows.append(
                {
                    "trade_date": d,
                    "rank": rank,
                    "concept_tier": str(r.get("concept_tier", "")),
                    "zt_count": zt_v,
                    "constituent_count": cons_v,
                    "zt_ratio_pct": ratio_v,
                    "max_lb": int(r.get("max_lb", 0)),
                    "multi_lb_count": int(r.get("multi_lb_count", 0)),
                    "zb_count": int(r.get("zb_count", 0)),
                    "dt_count": int(r.get("dt_count", 0)),
                    "prev_zt_count": int(r.get("prev_zt_count", 0)),
                    "promo_rate_pct": (
                        float(r["promo_rate_pct"]) if pd.notna(r.get("promo_rate_pct")) else None
                    ),
                    "zt_amount_yi": float(r.get("zt_amount_yi", 0.0)),
                    "theme_score": float(r.get("theme_score", 0.0)),
                    "core_zt_count": int(r["core_zt_count"]) if ("core_zt_count" in r.index and pd.notna(r.get("core_zt_count"))) else int(r.get("zt_count", 0)),
                    "purity_pct": float(r["purity_pct"]) if ("purity_pct" in r.index and pd.notna(r.get("purity_pct"))) else None,
                    "is_pseudo_theme": bool(r.get("is_pseudo_theme", False)),
                    "zt_codes": str(r.get("zt_codes", "") or ""),
                    "leader_sample": str(r.get("leader_sample", "") or ""),
                }
            )
        else:
            # 当日该概念涨停 < 2 只未进入 hot_concepts，从原始 zt/zb/dt 补齐真实零星计数
            zt_cnt, max_lb, multi_lb, zb_cnt, dt_cnt, zt_amt, leaders, zt_codes_str = _scan_concept_from_pools(
                d, concept_name
            )
            ratio_fb = round(zt_cnt / fallback_cons * 100.0, 2) if (fallback_cons and fallback_cons > 0) else None
            rows.append(
                {
                    "trade_date": d,
                    "rank": None,
                    "concept_tier": "零星" if zt_cnt > 0 else "无",
                    "zt_count": zt_cnt,
                    "constituent_count": fallback_cons,
                    "zt_ratio_pct": ratio_fb,
                    "max_lb": max_lb,
                    "multi_lb_count": multi_lb,
                    "zb_count": zb_cnt,
                    "dt_count": dt_cnt,
                    "prev_zt_count": 0,
                    "promo_rate_pct": None,
                    "zt_amount_yi": zt_amt,
                    "theme_score": 0.0,
                    "core_zt_count": zt_cnt,
                    "purity_pct": None,
                    "is_pseudo_theme": False,
                    "zt_codes": zt_codes_str,
                    "leader_sample": leaders,
                }
            )

    return pd.DataFrame(rows)


def _scan_concept_from_pools(
    date_str: str, concept_name: str
) -> tuple[int, int, int, int, int, float, str, str]:
    """当概念涨停不足 2 只时，直接从当日 boards 池扫描真实涨停/炸板/跌停计数（避免漏掉单票跌停信号）。"""
    bdir = DAILY_BOARDS_DIR / date_str
    zt_cnt = max_lb = multi_lb = zb_cnt = dt_cnt = 0
    zt_amt = 0.0
    leaders = ""
    zt_codes_str = ""
    target_canon = canonical_concept_name(concept_name)

    def _has_concept(val: Any) -> bool:
        if pd.isna(val):
            return False
        return target_canon in {
            canonical_concept_name(c.strip())
            for c in str(val).split("|")
            if c.strip() and is_valid_concept(c.strip())
        }

    zt_p = bdir / "zt_pool.parquet"
    if zt_p.exists():
        zt = pd.read_parquet(zt_p)
        if not zt.empty and "concepts" in zt.columns:
            sub = zt[zt["concepts"].map(_has_concept)]
            if not sub.empty:
                lbs = pd.to_numeric(sub["连板数"], errors="coerce").fillna(1).astype(int)
                amts = pd.to_numeric(sub["成交额"], errors="coerce").fillna(0.0) / 1e8
                zt_cnt = len(sub)
                max_lb = int(lbs.max())
                multi_lb = int((lbs >= 2).sum())
                zt_amt = round(float(amts.sum()), 2)
                leaders = ", ".join(
                    f"{n}({lb}板)" for n, lb in zip(sub["名称"].tolist(), lbs.tolist())
                )
                if "code" in sub.columns:
                    zt_codes_str = "|".join(sub["code"].astype(str).tolist())

    for fname, is_zb in (("zb_pool.parquet", True), ("dt_pool.parquet", False)):
        p = bdir / fname
        if p.exists():
            df = pd.read_parquet(p)
            if not df.empty and "concepts" in df.columns:
                cnt = int(df["concepts"].map(_has_concept).sum())
                if is_zb:
                    zb_cnt = cnt
                else:
                    dt_cnt = cnt

    return zt_cnt, max_lb, multi_lb, zb_cnt, dt_cnt, zt_amt, leaders, zt_codes_str


def _load_market_pcts(trade_date: str) -> dict[str, float | None]:
    """读取当日上证、创业板、中证1000、国证2000与全市场中位数涨跌幅。"""
    out: dict[str, float | None] = {
        "sh": None,
        "cyb": None,
        "csi1000": None,
        "small_cap": None,
        "median": None,
    }
    if not MARKET_STATS_PATH.exists():
        return out
    st = pd.read_parquet(MARKET_STATS_PATH)
    srow = st[st["trade_date"] == trade_date]
    if srow.empty:
        return out
    r = srow.iloc[0]
    for key, col in (
        ("sh", "sh_pct_chg"),
        ("cyb", "cyb_pct_chg"),
        ("csi1000", "csi1000_pct_chg"),
        ("small_cap", "small_cap_pct_chg"),
        ("median", "market_median_pct"),
    ):
        if col in r.index and pd.notna(r.get(col)):
            out[key] = float(r[col])
    return out


def classify_theme_resonance(
    concept_tier: str,
    zt_count: int,
    *,
    dt_count: int = 0,
    promo_rate_pct: float | None = None,
    stage: str = "",
    market_pcts: dict[str, float | None] | None = None,
    stock_res_counts: dict[str, int] | None = None,
) -> str:
    """结合大盘/小盘强弱与题材成分股分时共振占比，判定题材与大盘关系（共振/分离/逆势/背离）。"""
    mp = market_pcts or {}
    if not any(v is not None for v in mp.values()):
        return "独立走强" if concept_tier in ("主线级", "板块效应") else "支线轮动"

    sh_v = float(mp["sh"]) if mp.get("sh") is not None else 0.0
    cyb_v = float(mp["cyb"]) if mp.get("cyb") is not None else 0.0
    csi_v = float(mp["csi1000"]) if mp.get("csi1000") is not None else 0.0
    small_v = float(mp["small_cap"]) if mp.get("small_cap") is not None else 0.0
    med_v = float(mp["median"]) if mp.get("median") is not None else None

    broad_strong = (med_v is not None and med_v >= 1.0) or (small_v >= 1.5) or (csi_v >= 1.5)
    idx_strong = (sh_v >= 0.8) or (cyb_v >= 1.5)
    market_strong = broad_strong or idx_strong

    broad_weak = (med_v is not None and med_v <= -0.65) or (small_v <= -1.0) or (csi_v <= -1.0)
    idx_weak = (sh_v <= -0.3) or (cyb_v <= -1.0)
    market_weak = broad_weak or idx_weak
    size_split = (cyb_v >= 0.9 or sh_v >= 0.6) and (med_v is not None and med_v <= -0.4)

    counts = stock_res_counts or {}
    sync_n = int(counts.get("大盘共振拉升", 0))
    counter_n = int(counts.get("逆势破局拉升", 0)) + int(counts.get("逆势抗跌承接", 0))
    indep_n = int(counts.get("独立强攻", 0))
    weak_n = int(counts.get("逆势领跌/独立核按钮", 0)) + int(counts.get("顺势杀跌", 0))
    attack_n = sync_n + counter_n + indep_n

    if stage == "退潮期" or (weak_n >= 2 and weak_n > attack_n and zt_count < 8) or (dt_count >= 2 and zt_count < 6):
        return "与盘背离" if (market_strong or (med_v is not None and med_v >= 0.4)) else "弱势分歧"

    if market_strong and not size_split:
        if attack_n > 0:
            sync_ratio = sync_n / attack_n
            indep_ratio = indep_n / attack_n
            if sync_ratio >= 0.5 and sync_n >= 2:
                if dt_count >= 1 or weak_n >= 1:
                    return "大盘共振(分化)" if zt_count >= 8 else "共振分化"
                if concept_tier == "主线级" and (zt_count >= 12 or (promo_rate_pct or 0.0) >= 40.0):
                    return "大盘共振主线"
                if concept_tier in ("主线级", "板块效应") and (promo_rate_pct or 0.0) >= 40.0:
                    return "共振加速"
                return "大盘共振"
            if indep_ratio > sync_ratio or indep_n >= 3:
                return "独立走强"
            return "顺势跟涨"
        if concept_tier == "主线级":
            return "大盘共振主线"
        if concept_tier == "板块效应":
            return "大盘共振"
        return "顺势跟涨"

    if market_weak or size_split:
        if attack_n > 0:
            if counter_n >= 2 or ((counter_n >= 1 or indep_n >= 4) and (concept_tier == "主线级" or zt_count >= 8)):
                return "逆势破局"
            if indep_n >= 3 and weak_n == 0:
                return "独立分离"
            if size_split and sync_n > indep_n + counter_n:
                return "指数共振"
            if concept_tier in ("主线级", "板块效应") or zt_count >= 5:
                return "逆势抗跌"
            return "分歧轮动"
        if concept_tier == "主线级" or zt_count >= 6:
            return "逆势破局"
        if concept_tier == "板块效应":
            return "逆势抗跌"
        return "分歧轮动"

    if attack_n > 0:
        sync_ratio = sync_n / attack_n
        indep_ratio = indep_n / attack_n
        if sync_ratio >= 0.55 and sync_n >= 3:
            return "指数联动"
        if indep_ratio >= 0.6 and indep_n >= 3:
            return "独立分离"
        if counter_n >= 1 and concept_tier in ("主线级", "板块效应"):
            return "逆势试盘"
    if concept_tier in ("主线级", "板块效应"):
        return "独立领涨"
    return "支线轮动"


def detect_main_themes(
    trade_date: str,
    *,
    rules: dict[str, Any] | None = None,
    extra_watch_concepts: list[str] | None = None,
    over_fetch: int | None = None,
) -> list[ThemeSignal]:
    """识别当日最具持续性与板块效应的 Top 主线题材（过滤泛概念与一日游噪音）。"""
    cfg = (rules or load_cycle_rules()).get("theme_radar", {})
    lookback = int(cfg.get("lookback_days", 5))
    top_n = int(cfg.get("top_n_themes", 5))
    min_display_zt = int(cfg.get("min_display_zt", 3))
    overlap_jaccard = float(cfg.get("overlap_dedup_jaccard", 0.60))
    min_purity_pct = float(cfg.get("min_purity_pct", 30.0))

    avail = list_available_theme_dates(up_to_date=trade_date)
    if not avail or avail[-1] != trade_date:
        return []

    window_dates = avail[-lookback:]
    day_dfs = {d: _load_hot_concepts_day(d) for d in window_dates}
    today_df = day_dfs[trade_date]
    if today_df.empty:
        return []

    # 读取当日多维指数与市场中位数涨跌幅用于共振判定
    market_pcts = _load_market_pcts(trade_date)

    # 候选池：今日非泛概念 Top 25 + 近 5 日出现过主线级/板块效应的概念 + 指定观察概念
    non_broad_today = today_df[~today_df["is_broad_concept"]].copy()
    candidates: set[str] = set(non_broad_today.head(25)["concept"].tolist())

    for d, df in day_dfs.items():
        if df.empty:
            continue
        strong = df[(~df["is_broad_concept"]) & (df["concept_tier"].isin(["主线级", "板块效应"]))]
        candidates.update(strong.head(10)["concept"].tolist())

    if extra_watch_concepts:
        candidates.update(extra_watch_concepts)

    signals: list[ThemeSignal] = []
    for concept in sorted(candidates):
        hist = get_theme_history(concept, trade_date, lookback_days=10)
        if hist.empty:
            continue
        today_row = hist.iloc[-1]
        h5 = hist.tail(lookback)

        zt_today = int(today_row["zt_count"])
        active_5d = int((h5["zt_count"] >= 3).sum())
        mainline_5d = int(h5["concept_tier"].isin(["主线级", "板块效应"]).sum())
        peak_zt_5d = int(h5["zt_count"].max())
        peak_zt_10d = int(hist["zt_count"].max())
        peak_lb_5d = int(h5["max_lb"].max())

        # 过滤既无当日强度、近 5 日也无主线惯性的弱题材；当日 0 只涨停转老主线；
        # 若某细分题材承载今日市场高标/双连板（如>=3板且连板>=2只，或>=4板），豁免保留
        is_watched = bool(extra_watch_concepts and concept in extra_watch_concepts)
        max_lb_today = int(today_row["max_lb"])
        multi_lb_today = int(today_row["multi_lb_count"])
        has_leader_height = (max_lb_today >= 3 and multi_lb_today >= 2) or (max_lb_today >= 4)
        if not is_watched:
            if zt_today == 0:
                continue
            if zt_today < min_display_zt and not has_leader_height and (mainline_5d == 0 or zt_today < 2):
                continue

        is_pseudo = bool(today_row.get("is_pseudo_theme", False))
        core_zt_today = int(today_row.get("core_zt_count", zt_today))
        purity_val = today_row.get("purity_pct")
        purity_num = float(purity_val) if pd.notna(purity_val) else None
        if not is_watched and is_pseudo and mainline_5d == 0:
            continue

        zt_ratio = today_row["zt_ratio_pct"] if pd.notna(today_row["zt_ratio_pct"]) else None
        promo = today_row["promo_rate_pct"] if pd.notna(today_row["promo_rate_pct"]) else None
        cons = int(today_row["constituent_count"]) if pd.notna(today_row["constituent_count"]) else None

        # 持续性综合主线分：当日主题分 + 多日持续加分 + 梯队高度加分 + 纯度调节 + 防一日游惩罚
        base_score = float(today_row["theme_score"])
        raw_continuity_bonus = active_5d * 5.5 + mainline_5d * 9.5 + peak_lb_5d * 2.2
        is_active_today = (zt_today >= min_display_zt) or has_leader_height
        continuity_bonus = raw_continuity_bonus if is_active_today else raw_continuity_bonus * 0.25
        height_bonus = 6.0 if (has_leader_height and zt_today < min_display_zt) else 0.0
        purity_adj = 0.0
        if purity_num is not None:
            if purity_num < min_purity_pct:
                purity_adj = -10.0
            elif purity_num >= 60.0:
                purity_adj = 4.0
        # 若昨日无涨停但今日放量爆发（新启动主线），不惩罚；若昨日涨停很多但今日晋级率<10%，轻度降权
        one_day_penalty = 0.0
        if int(today_row["prev_zt_count"]) >= 4 and promo is not None and promo < 10.0:
            one_day_penalty = 12.0

        cont_score = round(max(0.0, base_score + continuity_bonus + height_bonus + purity_adj - one_day_penalty), 2)
        resonance = classify_theme_resonance(
            str(today_row["concept_tier"]),
            zt_today,
            dt_count=int(today_row["dt_count"]),
            promo_rate_pct=float(promo) if promo is not None else None,
            market_pcts=market_pcts,
        )

        signals.append(
            ThemeSignal(
                trade_date=trade_date,
                concept=concept,
                concept_tier=str(today_row["concept_tier"]),
                zt_count=zt_today,
                constituent_count=cons,
                zt_ratio_pct=round(float(zt_ratio), 2) if zt_ratio is not None else None,
                max_lb=int(today_row["max_lb"]),
                multi_lb_count=int(today_row["multi_lb_count"]),
                zb_count=int(today_row["zb_count"]),
                dt_count=int(today_row["dt_count"]),
                prev_zt_count=int(today_row["prev_zt_count"]),
                promo_rate_pct=round(float(promo), 2) if promo is not None else None,
                zt_amount_yi=round(float(today_row["zt_amount_yi"]), 2),
                active_days_5d=active_5d,
                mainline_days_5d=mainline_5d,
                peak_zt_5d=peak_zt_5d,
                peak_zt_10d=peak_zt_10d,
                peak_lb_5d=peak_lb_5d,
                continuity_score=cont_score,
                resonance_tag=resonance,
                leader_sample=str(today_row["leader_sample"]),
                core_zt_count=core_zt_today,
                purity_pct=round(purity_num, 1) if purity_num is not None else None,
                history=hist,
            )
        )

    signals.sort(
        key=lambda s: (
            (s.zt_count >= min_display_zt) or (s.max_lb >= 4) or (s.max_lb >= 3 and s.multi_lb_count >= 2),
            s.continuity_score,
            s.core_zt_count,
            s.zt_count,
            s.max_lb,
        ),
        reverse=True,
    )

    # 同源题材重叠折叠：若两个候选细分题材当日涨停股集合 Jaccard >= 阈值，合并到高分主代表，防止同批票占满 Top5
    code_map: dict[str, set[str]] = {}
    if "zt_codes" in today_df.columns:
        for _, r in today_df.iterrows():
            raw_c = str(r.get("zt_codes", "") or "")
            if raw_c:
                code_map[str(r["concept"])] = {x for x in raw_c.split("|") if x}
    else:
        zt_p = DAILY_BOARDS_DIR / trade_date / "zt_pool.parquet"
        if zt_p.exists():
            zt_raw = pd.read_parquet(zt_p)
            if not zt_raw.empty and "concepts" in zt_raw.columns and "code" in zt_raw.columns:
                for _, zr in zt_raw.iterrows():
                    code_v = str(zr["code"])
                    for cc in str(zr["concepts"] or "").split("|"):
                        cc_s = canonical_concept_name(cc.strip())
                        if cc_s:
                            code_map.setdefault(cc_s, set()).add(code_v)

    deduped: list[ThemeSignal] = []
    watch_set = set(extra_watch_concepts or [])
    for sig in signals:
        if sig.concept in watch_set:
            deduped.append(sig)
            continue
        cur_codes = code_map.get(sig.concept, set())
        merged_into = None
        if cur_codes:
            for kept in deduped:
                kept_codes = code_map.get(kept.concept, set())
                if not kept_codes:
                    continue
                inter = len(cur_codes & kept_codes)
                union = len(cur_codes | kept_codes)
                if union > 0 and (inter / union) >= overlap_jaccard:
                    merged_into = kept
                    break
        if merged_into is not None:
            merged_into.merged_aliases.append(sig.concept)
            if merged_into.constituent_count is None and sig.constituent_count is not None:
                merged_into.constituent_count = sig.constituent_count
                if sig.constituent_count > 0:
                    merged_into.zt_ratio_pct = round(merged_into.zt_count / sig.constituent_count * 100.0, 2)
        else:
            deduped.append(sig)

    limit_n = int(over_fetch) if (over_fetch and over_fetch > 0) else top_n
    if not extra_watch_concepts:
        return deduped[:limit_n]

    # 保证 limit_n + 特别关注概念都包含在内
    top_list = deduped[:limit_n]
    top_names = {s.concept for s in top_list}
    for s in deduped[limit_n:]:
        if s.concept in extra_watch_concepts and s.concept not in top_names:
            top_list.append(s)
    return top_list


def _match_cluster_row(
    row: pd.Series,
    cluster_cfg: dict[str, Any],
    *,
    cluster_name: str = "",
    ovr_maps: dict[str, dict[str, set[str]]] | None = None,
) -> bool:
    """判断单只股票是否命中某个大主线题材簇（优先人工覆盖名单，其次概念或申万一/二级行业匹配）。"""
    code6 = normalize_code(str(row.get("code", "")))
    if ovr_maps is None:
        ovr_maps = get_theme_override_maps()
    if code6 and cluster_name:
        if code6 in ovr_maps["cluster_exclude"].get(cluster_name, set()):
            return False
        if code6 in ovr_maps["cluster_core"].get(cluster_name, set()):
            return True

    c_set = set(cluster_cfg.get("concepts") or [])
    sw1_set = set(cluster_cfg.get("sw1") or [])
    sw2_set = set(cluster_cfg.get("sw2") or [])

    if sw1_set and pd.notna(row.get("sw1")) and str(row["sw1"]).strip() in sw1_set:
        return True
    if sw2_set and pd.notna(row.get("sw2")) and str(row["sw2"]).strip() in sw2_set:
        return True
    if c_set and pd.notna(row.get("concepts")):
        canon_c_set = {canonical_concept_name(x) for x in c_set}
        row_cs = {canonical_concept_name(c.strip()) for c in str(row["concepts"]).split("|") if c.strip()}
        if row_cs & canon_c_set:
            h_list = _parse_hot_concepts_list(row.get("hot_concepts"))
            if cluster_cfg.get("exclude_tech_primary"):
                if is_tech_affinity_stock(row.get("sw1"), row.get("sw2"), h_list) and not any(
                    nm in canon_c_set for nm, _ in h_list[:3]
                ):
                    return False
            if cluster_cfg.get("require_tech_affinity"):
                return is_tech_affinity_stock(row.get("sw1"), row.get("sw2"), h_list)
            return True
    return False


def get_cluster_history(
    cluster_name: str,
    cluster_cfg: dict[str, Any],
    trade_date: str,
    *,
    lookback_days: int = 10,
) -> pd.DataFrame:
    """按个股代码去重统计某“大主线题材簇”（如泛消费）近 N 个交易日的完整演变序列。"""
    avail = list_available_theme_dates(up_to_date=trade_date)
    window_dates = avail[-lookback_days:]
    rows: list[dict[str, Any]] = []

    for d in window_dates:
        bdir = DAILY_BOARDS_DIR / d
        zt_p = bdir / "zt_pool.parquet"
        zb_p = bdir / "zb_pool.parquet"
        dt_p = bdir / "dt_pool.parquet"
        prev_p = bdir / "prev_zt_pool.parquet"

        zt = pd.read_parquet(zt_p) if zt_p.exists() else pd.DataFrame()
        zb = pd.read_parquet(zb_p) if zb_p.exists() else pd.DataFrame()
        dt = pd.read_parquet(dt_p) if dt_p.exists() else pd.DataFrame()
        prev = pd.read_parquet(prev_p) if prev_p.exists() else pd.DataFrame()

        ovr_maps = get_theme_override_maps()
        sub_zt = (
            zt[zt.apply(lambda r: _match_cluster_row(r, cluster_cfg, cluster_name=cluster_name, ovr_maps=ovr_maps), axis=1)].drop_duplicates(subset=["code"])
            if not zt.empty
            else pd.DataFrame()
        )
        sub_zb = (
            zb[zb.apply(lambda r: _match_cluster_row(r, cluster_cfg, cluster_name=cluster_name, ovr_maps=ovr_maps), axis=1)].drop_duplicates(subset=["code"])
            if not zb.empty
            else pd.DataFrame()
        )
        sub_dt = (
            dt[dt.apply(lambda r: _match_cluster_row(r, cluster_cfg, cluster_name=cluster_name, ovr_maps=ovr_maps), axis=1)].drop_duplicates(subset=["code"])
            if not dt.empty
            else pd.DataFrame()
        )
        sub_prev = (
            prev[prev.apply(lambda r: _match_cluster_row(r, cluster_cfg, cluster_name=cluster_name, ovr_maps=ovr_maps), axis=1)].drop_duplicates(subset=["code"])
            if not prev.empty
            else pd.DataFrame()
        )

        zt_cnt = len(sub_zt)
        max_lb = multi_lb = 0
        zt_amt_yi = 0.0
        leaders = ""
        zt_codes: set[str] = set()
        if not sub_zt.empty:
            sub_zt = sub_zt.copy()
            sub_zt["lb_num"] = pd.to_numeric(sub_zt["连板数"], errors="coerce").fillna(1).astype(int)
            sub_zt["amt_yi"] = pd.to_numeric(sub_zt["成交额"], errors="coerce").fillna(0.0) / 1e8
            sub_zt = sub_zt.sort_values(["lb_num", "amt_yi"], ascending=[False, False])
            max_lb = int(sub_zt["lb_num"].max())
            multi_lb = int((sub_zt["lb_num"] >= 2).sum())
            zt_amt_yi = round(float(sub_zt["amt_yi"].sum()), 2)
            leaders = ", ".join(
                f"{r['名称']}({r['lb_num']}板)" for _, r in sub_zt.head(5).iterrows()
            )
            zt_codes = set(sub_zt["code"].astype(str).tolist())

        prev_cnt = len(sub_prev)
        promo = None
        if prev_cnt > 0:
            prev_codes = set(sub_prev["code"].astype(str).tolist())
            promo = round(len(prev_codes & zt_codes) / prev_cnt * 100.0, 2)

        tier = (
            "主线级"
            if (zt_cnt >= 10 and multi_lb >= 2)
            else ("板块效应" if zt_cnt >= 5 else ("支线观察" if zt_cnt >= 3 else "零星"))
        )

        rows.append(
            {
                "trade_date": d,
                "rank": None,
                "concept_tier": tier,
                "zt_count": zt_cnt,
                "constituent_count": None,
                "zt_ratio_pct": None,
                "max_lb": max_lb,
                "multi_lb_count": multi_lb,
                "zb_count": len(sub_zb),
                "dt_count": len(sub_dt),
                "prev_zt_count": prev_cnt,
                "promo_rate_pct": promo,
                "zt_amount_yi": zt_amt_yi,
                "theme_score": round(zt_cnt * 2.5 + multi_lb * 3.0 + max_lb * 2.0, 2),
                "leader_sample": leaders,
            }
        )

    return pd.DataFrame(rows)


def detect_theme_clusters(
    trade_date: str,
    *,
    rules: dict[str, Any] | None = None,
) -> list[ThemeSignal]:
    """计算配置文件中所有“大主线题材簇”（如泛消费、华为科技链、国产算力与AI大模型）的当日强度与历史演变。"""
    full_rules = rules or load_cycle_rules()
    clusters_cfg = full_rules.get("theme_clusters") or {}
    if not clusters_cfg:
        return []

    market_pcts = _load_market_pcts(trade_date)

    out: list[ThemeSignal] = []
    for cname, ccfg in clusters_cfg.items():
        hist = get_cluster_history(cname, ccfg, trade_date, lookback_days=10)
        if hist.empty:
            continue
        cur = hist.iloc[-1]
        h5 = hist.tail(5)
        zt_today = int(cur["zt_count"])
        active_5d = int((h5["zt_count"] >= 5).sum())
        mainline_5d = int(h5["concept_tier"].isin(["主线级", "板块效应"]).sum())
        peak_zt_5d = int(h5["zt_count"].max())
        peak_zt_10d = int(hist["zt_count"].max())
        peak_lb_5d = int(h5["max_lb"].max())
        if zt_today < 3 and peak_zt_5d < 8:
            continue
        promo = float(cur["promo_rate_pct"]) if pd.notna(cur["promo_rate_pct"]) else None
        out.append(
            ThemeSignal(
                trade_date=trade_date,
                concept=cname,
                concept_tier=str(cur["concept_tier"]),
                zt_count=zt_today,
                constituent_count=None,
                zt_ratio_pct=None,
                max_lb=int(cur["max_lb"]),
                multi_lb_count=int(cur["multi_lb_count"]),
                zb_count=int(cur["zb_count"]),
                dt_count=int(cur["dt_count"]),
                prev_zt_count=int(cur["prev_zt_count"]),
                promo_rate_pct=promo,
                zt_amount_yi=float(cur["zt_amount_yi"]),
                active_days_5d=active_5d,
                mainline_days_5d=mainline_5d,
                peak_zt_5d=peak_zt_5d,
                peak_zt_10d=peak_zt_10d,
                peak_lb_5d=peak_lb_5d,
                continuity_score=round(float(cur["theme_score"]) + active_5d * 5.0, 2),
                resonance_tag=classify_theme_resonance(
                    str(cur["concept_tier"]),
                    zt_today,
                    dt_count=int(cur["dt_count"]),
                    promo_rate_pct=promo,
                    market_pcts=market_pcts,
                ),
                leader_sample=str(cur["leader_sample"]),
                history=hist,
            )
        )

    out.sort(key=lambda s: (s.zt_count, s.continuity_score), reverse=True)
    return out


def get_broad_sector_reference(trade_date: str, *, top_n: int = 5) -> dict[str, pd.DataFrame]:
    """返回当日大类泛概念（如信创/鸿蒙）与申万二级/三级行业参考表（独立展示，不抢细分题材榜首）。"""
    tdir = DAILY_THEMES_DIR / trade_date
    res: dict[str, pd.DataFrame] = {}
    hc_p = tdir / "hot_concepts.parquet"
    if hc_p.exists():
        hc = pd.read_parquet(hc_p)
        if not hc.empty and "is_broad_concept" in hc.columns:
            res["broad_concepts"] = (
                hc[hc["is_broad_concept"]]
                .sort_values(["zt_count", "theme_score"], ascending=[False, False])
                .head(top_n)
                .reset_index(drop=True)
            )
    hi_p = tdir / "hot_industries.parquet"
    if hi_p.exists():
        hi = pd.read_parquet(hi_p)
        if not hi.empty:
            res["industries"] = hi.head(top_n).reset_index(drop=True)
    return res


def detect_recent_ebb_mainlines(
    trade_date: str,
    *,
    exclude_concepts: set[str] | None = None,
    min_peak_zt: int = 10,
    top_n: int = 3,
) -> list[ThemeSignal]:
    """自动找出近 10 个交易日曾达到主线级（峰值涨停>=10只）、但当前已回落进入分化/退潮的老主线，供持续跟踪是否孕育二波。"""
    avail = list_available_theme_dates(up_to_date=trade_date)
    window = avail[-10:]
    if len(window) < 3:
        return []

    exclude = exclude_concepts or set()
    peak_map: dict[str, int] = {}
    for d in window[:-1]:
        df = _load_hot_concepts_day(d)
        if df.empty:
            continue
        sub = df[(~df["is_broad_concept"]) & (df["zt_count"] >= min_peak_zt)]
        for _, r in sub.iterrows():
            c = str(r["concept"])
            if c in exclude:
                continue
            peak_map[c] = max(peak_map.get(c, 0), int(r["zt_count"]))

    out: list[ThemeSignal] = []
    for concept, peak_val in sorted(peak_map.items(), key=lambda x: x[1], reverse=True):
        hist = get_theme_history(concept, trade_date, lookback_days=10)
        if hist.empty:
            continue
        cur = hist.iloc[-1]
        zt_today = int(cur["zt_count"])
        if zt_today >= peak_val * 0.5:
            continue
        h5 = hist.tail(5)
        out.append(
            ThemeSignal(
                trade_date=trade_date,
                concept=concept,
                concept_tier=str(cur["concept_tier"]),
                zt_count=zt_today,
                constituent_count=int(cur["constituent_count"]) if pd.notna(cur["constituent_count"]) else None,
                zt_ratio_pct=float(cur["zt_ratio_pct"]) if pd.notna(cur["zt_ratio_pct"]) else None,
                max_lb=int(cur["max_lb"]),
                multi_lb_count=int(cur["multi_lb_count"]),
                zb_count=int(cur["zb_count"]),
                dt_count=int(cur["dt_count"]),
                prev_zt_count=int(cur["prev_zt_count"]),
                promo_rate_pct=float(cur["promo_rate_pct"]) if pd.notna(cur["promo_rate_pct"]) else None,
                zt_amount_yi=float(cur["zt_amount_yi"]),
                active_days_5d=int((h5["zt_count"] >= 3).sum()),
                mainline_days_5d=int(h5["concept_tier"].isin(["主线级", "板块效应"]).sum()),
                peak_zt_5d=int(h5["zt_count"].max()),
                peak_zt_10d=int(hist["zt_count"].max()),
                peak_lb_5d=int(h5["max_lb"].max()),
                continuity_score=float(peak_val),
                resonance_tag="老主线跟踪",
                leader_sample=str(cur["leader_sample"]),
                history=hist,
            )
        )
        if len(out) >= top_n:
            break
    return out


def detect_emerging_broad_candidates(
    trade_date: str,
    *,
    min_zt_count: int = 4,
    top_n: int = 6,
    exclude_concepts: set[str] | None = None,
) -> list[dict[str, Any]]:
    """动态发现尚未纳入第三部分主线/老主线的活跃新题材（含成分股>240大分支与未入榜新细分），并附带对应涨停个股清单。"""
    hc_p = DAILY_THEMES_DIR / trade_date / "hot_concepts.parquet"
    if not hc_p.exists():
        return []
    df = pd.read_parquet(hc_p)
    if df.empty or "is_broad_concept" not in df.columns:
        return []

    col_cfg = load_collector_config().get("hot_concept", {})
    blacklist = {canonical_concept_name(x) for x in (col_cfg.get("blacklist", []) or [])}
    ignore = BROAD_CONCEPTS | blacklist | {canonical_concept_name(x) for x in (exclude_concepts or set())}

    # 两类潜力候选：
    # 1) 被“成分股>240”拦下的活跃分支（zt_count >= min_zt_count）
    # 2) 未入榜/未归入第三部分的细分概念（zt_count >= 3 或有>=2板且zt_count>=2）
    mask_broad = (df["is_broad_concept"]) & (df["zt_count"] >= min_zt_count)
    mask_niche = (~df["is_broad_concept"]) & (
        (df["zt_count"] >= 3) | ((df["zt_count"] >= 2) & (df["max_lb"] >= 2))
    )
    sub = df[(~df["concept"].isin(ignore)) & (mask_broad | mask_niche)].sort_values(
        ["zt_count", "max_lb", "theme_score"], ascending=[False, False, False]
    )

    zt_lookup: dict[str, dict[str, Any]] = {}
    zt_p = DAILY_BOARDS_DIR / trade_date / "zt_pool.parquet"
    if zt_p.exists():
        zdf = pd.read_parquet(zt_p)
        if not zdf.empty and "code" in zdf.columns:
            for _, zr in zdf.iterrows():
                cd = normalize_code(str(zr.get("code", "") or zr.get("代码", "")))
                if not cd:
                    continue
                amt = float(pd.to_numeric(zr.get("成交额"), errors="coerce") or 0.0) / 1e8
                lb = int(pd.to_numeric(zr.get("连板数"), errors="coerce") or 1)
                zt_lookup[cd] = {
                    "code": cd,
                    "name": str(zr.get("名称", "") or ""),
                    "lb_days": lb,
                    "amount_yi": round(amt, 2),
                }

    results: list[dict[str, Any]] = []
    for _, r in sub.head(top_n).iterrows():
        raw_codes = [normalize_code(x) for x in str(r.get("zt_codes", "") or "").split("|") if x.strip()]
        stocks: list[dict[str, Any]] = []
        for cd in raw_codes:
            info = zt_lookup.get(cd)
            if info:
                stocks.append(info)
        stocks.sort(key=lambda x: (x["lb_days"], x["amount_yi"]), reverse=True)
        stocks = stocks[:6]
        stocks_text = ", ".join(f"{s['name']}({s['lb_days']}板)" for s in stocks) or str(r.get("leader_sample", "") or "")
        cons = int(r["constituent_count"]) if pd.notna(r.get("constituent_count")) else None
        zt_cnt = int(r["zt_count"])
        ratio = round(zt_cnt / cons * 100.0, 2) if (cons and cons > 0) else None
        results.append(
            {
                "concept": str(r["concept"]),
                "zt_count": zt_cnt,
                "constituent_count": cons,
                "zt_ratio_pct": ratio,
                "max_lb": int(r.get("max_lb", 0)),
                "is_broad": bool(r.get("is_broad_concept", False)),
                "leader_sample": str(r.get("leader_sample", "") or ""),
                "stocks": stocks,
                "stocks_text": stocks_text,
            }
        )
    return results


_GENERIC_NAME_CHARS = set(
    "股份有限科技新材材料电气电子智能自动机械设备工业中天华大东国通海光德金恒正威信飞特安实控开集团联创发展建设医药能源汽车精密宏远江河湖山城新老高长双达三四五六七八九十百千万亿"
)


def detect_naming_clues(
    trade_date: str,
    *,
    min_count: int = 3,
    min_industries: int = 3,
    top_n: int = 2,
) -> list[dict[str, Any]]:
    """自动嗅探跨至少 3 个申万一级行业的涨停股共享字根，用于辅助发现未知的生肖/命名玄学暗线（跳过已配置虚拟题材字符）。"""
    zt_p = DAILY_BOARDS_DIR / trade_date / "zt_pool.parquet"
    if not zt_p.exists():
        return []
    zt = pd.read_parquet(zt_p)
    if zt.empty or "名称" not in zt.columns:
        return []

    covered_chars: set[str] = set()
    for vr in get_virtual_theme_rules():
        for k in ("core_re", "ext_re"):
            pat = vr.get(k)
            if pat is not None:
                for ch in pat.pattern:
                    if "\u4e00" <= ch <= "\u9fff":
                        covered_chars.add(ch)

    char_hits: dict[str, list[dict[str, Any]]] = {}
    for _, r in zt.iterrows():
        nm = str(r.get("名称", "") or "").strip()
        if not nm or "ST" in nm.upper():
            continue
        sw1 = str(r.get("sw1", "") or r.get("所属行业", "") or "").strip()
        lb = int(pd.to_numeric(r.get("连板数"), errors="coerce") or 1)
        amt = round(float(pd.to_numeric(r.get("成交额"), errors="coerce") or 0.0) / 1e8, 2)
        seen_ch: set[str] = set()
        for ch in nm:
            if not ("\u4e00" <= ch <= "\u9fff") or ch in _GENERIC_NAME_CHARS or ch in covered_chars or ch in seen_ch:
                continue
            seen_ch.add(ch)
            char_hits.setdefault(ch, []).append(
                {"name": nm, "lb_days": lb, "sw1": sw1, "amount_yi": amt}
            )

    clues: list[dict[str, Any]] = []
    for ch, items in char_hits.items():
        if len(items) < min_count:
            continue
        inds = {it["sw1"] for it in items if it["sw1"]}
        if len(inds) < min_industries:
            continue
        max_lb = max(it["lb_days"] for it in items)
        if len(items) < 4 and max_lb < 2:
            continue
        items_s = sorted(items, key=lambda x: (x["lb_days"], x["amount_yi"]), reverse=True)
        clues.append(
            {
                "char": ch,
                "zt_count": len(items_s),
                "industry_count": len(inds),
                "max_lb": max_lb,
                "stocks_text": ", ".join(f"{it['name']}({it['lb_days']}板)" for it in items_s[:6]),
            }
        )
    clues.sort(key=lambda x: (x["zt_count"], x["industry_count"], x["max_lb"]), reverse=True)
    return clues[:top_n]


