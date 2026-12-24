"""题材汇总与申万三级行业聚合（同时作为 taxonomy_rules 与 concept_fetcher 的统一门面）。"""

from __future__ import annotations

from typing import Any

import pandas as pd

from .concept_fetcher import (  # noqa: F401
    TAXONOMY_CACHE_PATH,
    THS_CONCEPT_META_PATH,
    enrich_pool_with_taxonomy,
    ensure_stock_taxonomy,
    extract_snapshot_from_pools,
    fetch_ths_concept_flow_and_meta,
    load_concept_meta_map,
    load_stock_hot_snapshot,
    refresh_hot_keywords_in_taxonomy,
    save_stock_hot_snapshot,
)
from .taxonomy_rules import (  # noqa: F401
    BROAD_CONCEPTS,
    CONCEPT_CANONICAL_ALIAS,
    CONCEPT_HOT_SUPPORT,
    CONCEPT_THS_ALIAS,
    TECH_AFFINITY_CONCEPTS,
    _calc_concept_weight,
    _parse_hot_concepts_list,
    _split_concepts,
    canonical_concept_name,
    get_theme_override_maps,
    get_virtual_theme_rules,
    inject_virtual_themes_to_pool,
    is_tech_affinity_stock,
    is_valid_concept,
    match_virtual_themes_for_stock,
)
from .utils import normalize_code, to_numeric_safe


def summarize_hot_concepts(
    *,
    zt_df: pd.DataFrame,
    zb_df: pd.DataFrame,
    dt_df: pd.DataFrame,
    prev_zt_df: pd.DataFrame,
    concept_meta_map: dict[str, int],
    ths_concept_flow_df: pd.DataFrame | None = None,
    concept_cfg: dict[str, Any] | None = None,
) -> tuple[pd.DataFrame, list[str]]:
    """按精细概念题材展开聚合涨跌停、主驱动纯度、梯队、晋级率与涨停密度，抑制蹭概念假主线。"""
    cfg = concept_cfg or {}
    broad_max = int(cfg.get("broad_max_constituents", 240))
    min_zt = int(cfg.get("min_zt_count", 3))
    sector_zt = int(cfg.get("sector_effect_zt_count", 5))
    sector_ratio = float(cfg.get("sector_effect_ratio_pct", 5.0))
    mainline_zt = int(cfg.get("mainline_zt_count", 10))
    mainline_ratio = float(cfg.get("mainline_ratio_pct", 8.0))
    min_core_zt = int(cfg.get("min_core_zt_for_mainline", 3))
    min_purity = float(cfg.get("min_purity_pct", 35.0))
    whitelist = {canonical_concept_name(x) for x in (cfg.get("whitelist", []) or [])}
    blacklist = {canonical_concept_name(x) for x in (cfg.get("blacklist", []) or [])}

    if zt_df.empty or "concepts" not in zt_df.columns:
        return pd.DataFrame(), []

    zt_work = zt_df.copy()
    zt_work["连板数_num"] = to_numeric_safe(zt_work.get("连板数", pd.Series(dtype=float))).fillna(1).astype(int)
    zt_work["成交额_亿"] = (to_numeric_safe(zt_work.get("成交额", pd.Series(dtype=float))).fillna(0.0) / 1e8).round(2)
    today_zt_codes = set(zt_work["code"].tolist())

    ovr = get_theme_override_maps()
    theme_core_ovr = ovr["theme_core"]
    theme_excl_ovr = ovr["theme_exclude"]
    code_to_core_themes: dict[str, set[str]] = {}
    for tc, cset in theme_core_ovr.items():
        for cd in cset:
            code_to_core_themes.setdefault(cd, set()).add(tc)

    vrules = get_virtual_theme_rules()
    vmap = {vr["name"]: vr for vr in vrules}

    concept_zt_rows: dict[str, list[dict[str, Any]]] = {}
    for _, r in zt_work.iterrows():
        code6 = normalize_code(str(r.get("code", "")))
        stock_name = str(r.get("名称", "") or "")
        c_list = _split_concepts(r.get("concepts"))
        v_matches = match_virtual_themes_for_stock(code6, stock_name, vrules)
        for vn in v_matches:
            if vn not in c_list:
                c_list.append(vn)
        for forced_c in code_to_core_themes.get(code6, set()):
            if forced_c not in c_list:
                c_list.append(forced_c)
        if not c_list:
            continue
        precise_set = set(_split_concepts(r.get("precise_concepts")))
        hot_list = _parse_hot_concepts_list(r.get("hot_concepts"))
        raw_top = str(r.get("top_hot_concept", "") or "").strip() if pd.notna(r.get("top_hot_concept")) else ""
        top_hot = canonical_concept_name(raw_top) if raw_top and is_valid_concept(raw_top) else ""

        for c in c_list:
            if c in blacklist or code6 in theme_excl_ovr.get(c, set()):
                continue
            is_ovr_core = code6 in theme_core_ovr.get(c, set())
            vw = v_matches.get(c)
            if is_ovr_core:
                w = 1.0
            elif vw is not None:
                w = vw
            else:
                w = _calc_concept_weight(
                    c,
                    all_concepts=c_list,
                    precise_set=precise_set,
                    hot_list=hot_list,
                    top_hot=top_hot,
                    sw1=r.get("sw1", ""),
                    sw2=r.get("sw2", ""),
                )
            heat_dict = dict(hot_list)
            em_heat = int(heat_dict.get(c, 0))
            if em_heat == 0 and w >= 0.65 and hot_list:
                sup_set = CONCEPT_HOT_SUPPORT.get(c, set())
                em_heat = int(max((sc for nm, sc in hot_list[:4] if nm in sup_set), default=0) * 0.35)
            is_primary = bool(is_ovr_core or (vw is not None and vw >= 0.95) or top_hot == c or (hot_list and hot_list[0][0] == c))
            concept_zt_rows.setdefault(c, []).append(
                {
                    "code": r["code"],
                    "name": stock_name,
                    "lb": int(r["连板数_num"]),
                    "amt_yi": float(r["成交额_亿"]),
                    "weight": round(w, 2),
                    "em_heat": em_heat,
                    "is_primary": is_primary,
                }
            )

    def _count_codes_by_concept(df: pd.DataFrame) -> dict[str, set[str]]:
        res: dict[str, set[str]] = {}
        if df.empty or "concepts" not in df.columns or "code" not in df.columns:
            return res
        for _, r in df.iterrows():
            code = normalize_code(str(r["code"]))
            cs = _split_concepts(r.get("concepts"))
            if vrules:
                for vn in match_virtual_themes_for_stock(code, str(r.get("名称", "") or ""), vrules):
                    if vn not in cs:
                        cs.append(vn)
            for forced_c in code_to_core_themes.get(code, set()):
                if forced_c not in cs:
                    cs.append(forced_c)
            for c in cs:
                if c not in blacklist and code not in theme_excl_ovr.get(c, set()):
                    res.setdefault(c, set()).add(code)
        return res

    zb_map = _count_codes_by_concept(zb_df)
    dt_map = _count_codes_by_concept(dt_df)
    prev_map = _count_codes_by_concept(prev_zt_df)

    ths_flow_map: dict[str, tuple[float | None, float | None]] = {}
    if ths_concept_flow_df is not None and not ths_concept_flow_df.empty and "concept_name" in ths_concept_flow_df.columns:
        for _, r in ths_concept_flow_df.iterrows():
            cname = canonical_concept_name(str(r["concept_name"]).strip())
            pct = float(r["pct_chg"]) if pd.notna(r.get("pct_chg")) else None
            net = float(r["net_inflow_yi"]) if pd.notna(r.get("net_inflow_yi")) else None
            ths_flow_map[cname] = (pct, net)

    records: list[dict[str, Any]] = []
    for concept, stock_list in concept_zt_rows.items():
        uniq: dict[str, dict[str, Any]] = {}
        for s in stock_list:
            prev_s = uniq.get(s["code"])
            if prev_s is None or s["weight"] > prev_s["weight"]:
                uniq[s["code"]] = s
        items = sorted(
            uniq.values(),
            key=lambda x: (x["weight"] >= 0.55, x["lb"], x["weight"], x["amt_yi"]),
            reverse=True,
        )
        zt_cnt = len(items)
        if zt_cnt < 2:
            continue

        core_items = [x for x in items if x["weight"] >= 0.55]
        core_zt_cnt = len(core_items)
        primary_cnt = sum(1 for x in items if x["is_primary"])
        effective_zt = round(sum(x["weight"] for x in items), 2)
        purity_pct = round(core_zt_cnt / zt_cnt * 100.0, 1)
        em_zt_heat = int(sum(x.get("em_heat", 0) for x in items))

        max_lb = max(x["lb"] for x in items)
        core_max_lb = max((x["lb"] for x in core_items), default=max_lb)
        multi_lb_cnt = sum(1 for x in items if x["lb"] >= 2)
        core_multi_lb = sum(1 for x in core_items if x["lb"] >= 2)
        zt_amt_yi = round(sum(x["amt_yi"] for x in items), 2)
        zb_cnt = len(zb_map.get(concept, set()))
        dt_cnt = len(dt_map.get(concept, set()))

        prev_codes = prev_map.get(concept, set())
        prev_cnt = len(prev_codes)
        promo_rate = (
            round(len(prev_codes & today_zt_codes) / prev_cnt * 100.0, 2)
            if prev_cnt > 0
            else None
        )

        ths_key = CONCEPT_THS_ALIAS.get(concept, concept)
        cons_cnt = (
            vmap[concept]["constituent_count"]
            if (concept in vmap and vmap[concept].get("constituent_count"))
            else (concept_meta_map.get(concept) or concept_meta_map.get(ths_key))
        )
        zt_ratio = (
            round(zt_cnt / cons_cnt * 100.0, 2)
            if (cons_cnt is not None and cons_cnt > 0)
            else None
        )

        is_broad = (concept not in whitelist) and (
            (concept in BROAD_CONCEPTS)
            or (cons_cnt is not None and cons_cnt > broad_max)
        )
        is_pseudo = (not is_broad) and (core_zt_cnt < 2 and purity_pct < min_purity)

        if is_broad:
            tier = "泛概念"
        elif is_pseudo:
            tier = "支线观察" if (zt_cnt >= 5 and core_zt_cnt >= 1) else "零星"
        elif (
            (zt_cnt >= mainline_zt and multi_lb_cnt >= 2 and core_zt_cnt >= min_core_zt)
            or (
                zt_ratio is not None
                and zt_ratio >= mainline_ratio
                and zt_cnt >= 6
                and multi_lb_cnt >= 1
                and core_zt_cnt >= 2
            )
        ):
            tier = "主线级"
        elif (zt_cnt >= sector_zt and (core_zt_cnt >= 2 or purity_pct >= min_purity)) or (
            zt_ratio is not None and zt_ratio >= sector_ratio and zt_cnt >= 3 and core_zt_cnt >= 2
        ):
            tier = "板块效应"
        elif zt_cnt >= min_zt and (core_zt_cnt >= 1 or effective_zt >= 1.5):
            tier = "支线观察"
        else:
            tier = "零星"

        flow_pair = ths_flow_map.get(concept) or ths_flow_map.get(ths_key) or (None, None)
        ths_pct = flow_pair[0]
        ths_net = flow_pair[1]

        effective_ratio = zt_ratio if zt_ratio is not None else min(effective_zt * 1.1, 10.0)
        amt_bonus = min(zt_amt_yi / 30.0, 10.0)
        purity_bonus = (purity_pct / 100.0) * 8.0
        em_heat_bonus = min(em_zt_heat / 90.0, 16.0)
        ths_bonus = 0.0
        if ths_pct is not None and ths_pct > 1.5:
            ths_bonus += min(ths_pct * 0.8, 5.0)
        if ths_net is not None and ths_net > 5.0:
            ths_bonus += min(ths_net / 15.0, 4.0)
        pseudo_penalty = 14.0 if is_pseudo else 0.0

        theme_score = round(
            max(
                0.0,
                effective_zt * 3.0
                + core_zt_cnt * 1.8
                + primary_cnt * 1.2
                + core_multi_lb * 2.5
                + core_max_lb * 1.4
                + effective_ratio * 0.9
                + amt_bonus
                + purity_bonus
                + em_heat_bonus
                + ths_bonus
                + (promo_rate or 0.0) * 0.04
                - pseudo_penalty,
            ),
            2,
        )

        leader_sample = ", ".join(f"{x['name']}({x['lb']}板)" for x in items[:4])
        zt_codes_str = "|".join(x["code"] for x in items)

        records.append(
            {
                "concept": concept,
                "concept_tier": tier,
                "is_broad_concept": is_broad,
                "is_pseudo_theme": is_pseudo,
                "theme_score": theme_score,
                "zt_count": zt_cnt,
                "core_zt_count": core_zt_cnt,
                "primary_driver_count": primary_cnt,
                "effective_zt": effective_zt,
                "purity_pct": purity_pct,
                "em_zt_heat": em_zt_heat,
                "constituent_count": cons_cnt,
                "zt_ratio_pct": zt_ratio,
                "max_lb": max_lb,
                "core_max_lb": core_max_lb,
                "multi_lb_count": multi_lb_cnt,
                "zb_count": zb_cnt,
                "dt_count": dt_cnt,
                "prev_zt_count": prev_cnt,
                "promo_rate_pct": promo_rate,
                "zt_amount_yi": zt_amt_yi,
                "ths_pct_chg": ths_pct,
                "ths_net_inflow_yi": ths_net,
                "leader_sample": leader_sample,
                "zt_codes": zt_codes_str,
            }
        )

    out_df = pd.DataFrame(records)
    if out_df.empty:
        return out_df, []

    out_df = out_df.sort_values(
        ["is_broad_concept", "theme_score", "core_zt_count", "zt_count"],
        ascending=[True, False, False, False],
    ).reset_index(drop=True)

    hot_concepts = out_df.loc[
        (~out_df["is_broad_concept"])
        & (~out_df["is_pseudo_theme"])
        & (out_df["concept_tier"].isin(["主线级", "板块效应", "支线观察"])),
        "concept",
    ].tolist()
    return out_df, hot_concepts


def summarize_hot_sw3_industries(
    zt_df: pd.DataFrame, zb_df: pd.DataFrame, dt_df: pd.DataFrame
) -> pd.DataFrame:
    """按申万三级细分行业聚合（比二级行业更精准，如区分化学制品下的具体细分赛道）。"""
    if zt_df.empty or "sw3" not in zt_df.columns:
        return pd.DataFrame()

    zt_work = zt_df.copy()
    zt_work["sw3_clean"] = zt_work["sw3"].fillna("").astype(str).str.strip()
    zt_work = zt_work[zt_work["sw3_clean"] != ""]
    if zt_work.empty:
        return pd.DataFrame()

    zt_work["连板数_num"] = to_numeric_safe(zt_work.get("连板数", pd.Series(dtype=float))).fillna(1).astype(int)
    zt_work["成交额_亿"] = (to_numeric_safe(zt_work.get("成交额", pd.Series(dtype=float))).fillna(0.0) / 1e8).round(2)

    zb_cnt_map = zb_df["sw3"].value_counts().to_dict() if (not zb_df.empty and "sw3" in zb_df.columns) else {}
    dt_cnt_map = dt_df["sw3"].value_counts().to_dict() if (not dt_df.empty and "sw3" in dt_df.columns) else {}

    rows: list[dict[str, Any]] = []
    for sw3, grp in zt_work.groupby("sw3_clean"):
        grp_s = grp.sort_values(["连板数_num", "成交额_亿"], ascending=[False, False])
        first = grp_s.iloc[0]
        rows.append(
            {
                "sw1": str(first.get("sw1", "") or ""),
                "sw2": str(first.get("sw2", "") or ""),
                "sw3": sw3,
                "zt_count": int(len(grp_s)),
                "max_lb": int(grp_s["连板数_num"].max()),
                "multi_lb_count": int((grp_s["连板数_num"] >= 2).sum()),
                "zb_count": int(zb_cnt_map.get(sw3, 0)),
                "dt_count": int(dt_cnt_map.get(sw3, 0)),
                "zt_amount_yi": round(float(grp_s["成交额_亿"].sum()), 2),
                "leader_sample": ", ".join(
                    f"{r['名称']}({r['连板数_num']}板)" for _, r in grp_s.head(3).iterrows()
                ),
            }
        )
    return (
        pd.DataFrame(rows)
        .sort_values(["zt_count", "max_lb", "zt_amount_yi"], ascending=[False, False, False])
        .reset_index(drop=True)
    )
