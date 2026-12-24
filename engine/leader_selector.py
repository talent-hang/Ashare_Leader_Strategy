"""主线板块内四类角色自动识别与选股/风控信号引擎：
1) 连板总龙头（空间龙，兼容 20cm/30cm 弹性高标）
2) 趋势中军（容量核心）
3) 日内先锋（身位 / 助攻龙）
4) 补涨龙头（高低切换龙）
+ 一票多概念主驱动标注 & 退潮/大面预警监测
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from .collectors.taxonomy import (
    BROAD_CONCEPTS,
    TECH_AFFINITY_CONCEPTS,
    _calc_concept_weight,
    _parse_hot_concepts_list,
    _split_concepts,
    canonical_concept_name,
    get_theme_override_maps,
    get_virtual_theme_rules,
    is_tech_affinity_stock,
    is_valid_concept,
    match_virtual_themes_for_stock,
)
from .collectors.utils import is_elastic_board, normalize_code
from .intraday_analyzer import IntradayContext, IntradayProfile, analyze_stock_intraday
from .paths import DAILY_BOARDS_DIR, load_leader_rules
from .theme_radar import _match_cluster_row, list_available_theme_dates


@dataclass
class StockRoleCard:
    trade_date: str
    concept: str
    code: str
    name: str
    role: str
    sub_tags: list[str]
    status: str              # 涨停 / 昨涨停续强 / 炸板 / 跌停 / 昨涨停大面
    lb_days: int
    pct_chg: float
    amount_yi: float
    float_mv_yi: float
    turnover_pct: float
    first_seal_time: str
    open_times: int
    sw3: str
    action_hint: str
    primary_driver: str = ""
    intraday: IntradayProfile | None = None
    seal_amount_yi: float | None = None


@dataclass
class ThemeRoleAnalysis:
    trade_date: str
    concept: str
    space_leaders: list[StockRoleCard] = field(default_factory=list)
    trend_pillars: list[StockRoleCard] = field(default_factory=list)
    intraday_pioneers: list[StockRoleCard] = field(default_factory=list)
    catchup_leaders: list[StockRoleCard] = field(default_factory=list)
    follow_ups: list[StockRoleCard] = field(default_factory=list)
    weak_alerts: list[StockRoleCard] = field(default_factory=list)

    @property
    def all_cards(self) -> list[StockRoleCard]:
        return (
            self.space_leaders
            + self.trend_pillars
            + self.intraday_pioneers
            + self.catchup_leaders
            + self.follow_ups
            + self.weak_alerts
        )


def _has_concept(val: Any, concept_names: str | set[str]) -> bool:
    if pd.isna(val):
        return False
    targets = (
        {canonical_concept_name(concept_names)}
        if isinstance(concept_names, str)
        else {canonical_concept_name(x) for x in concept_names}
    )
    items = {canonical_concept_name(c) for c in _split_concepts(val)}
    return bool(items & targets)


def _load_pool(date_str: str, filename: str) -> pd.DataFrame:
    p = DAILY_BOARDS_DIR / date_str / filename
    if not p.exists():
        return pd.DataFrame()
    return pd.read_parquet(p)


def _num(val: Any, default: float = 0.0) -> float:
    v = pd.to_numeric(val, errors="coerce")
    return default if pd.isna(v) else float(v)


def _prior_zt_counts_5d(trade_date: str) -> dict[str, int]:
    """统计截至 trade_date 前 5 个交易日（不含当日）各股票的涨停次数，用于识别低位补涨与 20cm 反包弹性龙。"""
    avail = list_available_theme_dates(up_to_date=trade_date)
    prev_days = [d for d in avail if d < trade_date][-5:]
    counts: dict[str, int] = {}
    for d in prev_days:
        df = _load_pool(d, "zt_pool.parquet")
        if df.empty or "code" not in df.columns:
            continue
        for c in df["code"].astype(str).tolist():
            counts[c] = counts.get(c, 0) + 1
    return counts


def _detect_primary_driver(
    row: pd.Series,
    current_concept: str,
    active_theme_scores: dict[str, float] | None = None,
) -> str:
    """判定一票多概念股票的“主驱动题材”：优先东财热词核心概念，其次取当日最强活跃概念。"""
    raw_hot = str(row.get("top_hot_concept", "") or "").strip() if pd.notna(row.get("top_hot_concept")) else ""
    top_hot = canonical_concept_name(raw_hot) if raw_hot and is_valid_concept(raw_hot) else ""
    if top_hot and top_hot not in BROAD_CONCEPTS:
        return top_hot

    c_list = [c for c in _split_concepts(row.get("concepts")) if c not in BROAD_CONCEPTS]
    if active_theme_scores and c_list:
        matched = [(c, active_theme_scores[c]) for c in c_list if c in active_theme_scores]
        if matched:
            matched.sort(key=lambda x: x[1], reverse=True)
            return matched[0][0]
    return c_list[0] if c_list else current_concept


def _build_action_hint(role: str, theme_stage: str, sub_tags: list[str]) -> str:
    if role == "退潮/走弱警示":
        return "核心大面/跌停，警惕板块退潮，忌接飞刀"
    if theme_stage == "启动期":
        if role in ("日内先锋", "连板总龙头"):
            return "启动先手核心，关注分时承接与次日强弱转化"
        if role == "趋势中军":
            return "容量资金进场信号，锚定趋势承接"
        return "观察次日晋级率，验证主线持续性"
    if theme_stage == "发酵期":
        if role == "连板总龙头":
            return "主线高度核心，注意区分缩量一字与充分换手"
        if role == "趋势中军":
            return "主线容量锚点，观察均线承接强度"
        if role == "日内先锋":
            return "早盘身位助攻龙，盯换手晋级或卡位力度"
        return "主线扩散补涨，聚焦前排换手质量"
    if theme_stage == "高潮期":
        if "缩量一字" in sub_tags:
            return "高潮一致缩量加速，持筹为主、忌盲目顶一字"
        if role in ("连板总龙头", "趋势中军"):
            return "高潮核心标，复盘重点防次日强分化"
        return "高潮后排跟风易在次日分化掉队"
    if theme_stage == "分化期":
        if role == "连板总龙头":
            return "分歧中检验真龙成色，盯主动抗跌/弱转强"
        if role == "趋势中军":
            return "中军承接定生死，放量不倒则主线未死"
        if role == "补涨龙头":
            return "高低切换承接资金，聚焦低位筹码干净的新生连板"
        return "去弱留强，杂毛掉队应淘汰"
    if theme_stage == "退潮期":
        if role == "补涨龙头":
            return "退潮尾声局部低位活口，谨防补跌"
        return "板块退潮阶段，防守为主、忌左侧接飞刀"
    return "继续观察板块持续性与梯队"


def _collect_weak_alerts(
    *,
    trade_date: str,
    label: str,
    dt_sub: pd.DataFrame,
    prev_sub: pd.DataFrame,
    rules: dict[str, Any],
) -> list[StockRoleCard]:
    """从跌停池切片与昨涨停池切片中提取退潮/大面预警卡片。"""
    cfg = rules.get("risk_alerts", {})
    big_loss_pct = float(cfg.get("core_big_loss_pct", -5.0))
    ld_pct = float(cfg.get("core_limit_down_pct", -9.5))

    alerts: list[StockRoleCard] = []
    seen: set[str] = set()

    if not dt_sub.empty:
        for _, r in dt_sub.iterrows():
            code = str(r.get("code", ""))
            seen.add(code)
            amt_yi = round(_num(r.get("成交额")) / 1e8, 2)
            mv_yi = round(_num(r.get("流通市值")) / 1e8, 2)
            tags = ["板块跌停"]
            if amt_yi >= 30.0 or mv_yi >= 150.0:
                tags.append("大容量核心跌停")
            alerts.append(
                StockRoleCard(
                    trade_date=trade_date,
                    concept=label,
                    code=code,
                    name=str(r.get("名称", "")),
                    role="退潮/走弱警示",
                    sub_tags=tags,
                    status="跌停",
                    lb_days=0,
                    pct_chg=round(_num(r.get("涨跌幅")), 2),
                    amount_yi=amt_yi,
                    float_mv_yi=mv_yi,
                    turnover_pct=round(_num(r.get("换手率")), 2),
                    first_seal_time=str(r.get("最后封板时间", "") or ""),
                    open_times=int(_num(r.get("开板次数"))),
                    sw3=str(r.get("sw3", "") or "") if pd.notna(r.get("sw3")) else "",
                    action_hint="板块核心封死跌停，强烈退潮警示，防守为主",
                )
            )

    if not prev_sub.empty:
        for _, r in prev_sub.iterrows():
            code = str(r.get("code", ""))
            pct = _num(r.get("涨跌幅"))
            if code in seen or pct > big_loss_pct:
                continue
            seen.add(code)
            amt_yi = round(_num(r.get("成交额")) / 1e8, 2)
            mv_yi = round(_num(r.get("流通市值")) / 1e8, 2)
            prev_lb = int(_num(r.get("昨日连板数"), 1))
            tags = [f"昨{prev_lb}板今大面"]
            if pct <= ld_pct:
                tags.append("核按钮跌停")
            if amt_yi >= 30.0:
                tags.append("放量大面")
            alerts.append(
                StockRoleCard(
                    trade_date=trade_date,
                    concept=label,
                    code=code,
                    name=str(r.get("名称", "")),
                    role="退潮/走弱警示",
                    sub_tags=tags,
                    status="昨涨停大面",
                    lb_days=0,
                    pct_chg=round(pct, 2),
                    amount_yi=amt_yi,
                    float_mv_yi=mv_yi,
                    turnover_pct=round(_num(r.get("换手率")), 2),
                    first_seal_time="",
                    open_times=0,
                    sw3=str(r.get("sw3", "") or "") if pd.notna(r.get("sw3")) else "",
                    action_hint="昨日涨停核心大幅亏钱，接力负反馈，忌追高/接飞刀",
                )
            )

    alerts.sort(key=lambda c: (c.pct_chg, -c.amount_yi))
    return alerts


def detect_concept_weak_alerts(
    trade_date: str,
    concept_name: str,
    *,
    rules: dict[str, Any] | None = None,
) -> list[StockRoleCard]:
    """扫描某概念当日的跌停股与昨日涨停今日大面股（用于退潮预警）。"""
    full_cfg = rules or load_leader_rules()
    dt_df = _load_pool(trade_date, "dt_pool.parquet")
    prev_df = _load_pool(trade_date, "prev_zt_pool.parquet")

    dt_sub = (
        dt_df[dt_df["concepts"].map(lambda v: _has_concept(v, concept_name))]
        if (not dt_df.empty and "concepts" in dt_df.columns)
        else pd.DataFrame()
    )
    prev_sub = (
        prev_df[prev_df["concepts"].map(lambda v: _has_concept(v, concept_name))]
        if (not prev_df.empty and "concepts" in prev_df.columns)
        else pd.DataFrame()
    )
    return _collect_weak_alerts(
        trade_date=trade_date, label=concept_name, dt_sub=dt_sub, prev_sub=prev_sub, rules=full_cfg
    )


def _extract_roles_from_subsets(
    *,
    trade_date: str,
    label: str,
    sub_zt: pd.DataFrame,
    prev_sub: pd.DataFrame,
    weak_alerts: list[StockRoleCard],
    theme_stage: str,
    peak_lb_recent: int,
    full_cfg: dict[str, Any],
    is_cluster: bool = False,
    active_theme_scores: dict[str, float] | None = None,
) -> ThemeRoleAnalysis:
    """统一执行四类角色拆解（供单一概念与大主线题材簇复用，避免逻辑重复）。"""
    roles_cfg = full_cfg.get("roles", {})
    sl_cfg = roles_cfg.get("space_leader", {})
    tp_cfg = roles_cfg.get("trend_pillar", {})
    ip_cfg = roles_cfg.get("intraday_pioneer", {})
    cu_cfg = roles_cfg.get("catchup_leader", {})

    result = ThemeRoleAnalysis(
        trade_date=trade_date,
        concept=label,
        weak_alerts=weak_alerts,
    )
    if sub_zt.empty:
        return result

    work = sub_zt.copy()
    work["lb_num"] = pd.to_numeric(work.get("连板数"), errors="coerce").fillna(1).astype(int)
    work["amt_yi"] = (pd.to_numeric(work.get("成交额"), errors="coerce").fillna(0.0) / 1e8).round(2)
    work["mv_yi"] = (pd.to_numeric(work.get("流通市值"), errors="coerce").fillna(0.0) / 1e8).round(2)
    work["turn_pct"] = pd.to_numeric(work.get("换手率"), errors="coerce").fillna(0.0).round(2)
    work["pct_num"] = pd.to_numeric(work.get("涨跌幅"), errors="coerce").fillna(10.0).round(2)
    work["seal_str"] = (
        work.get("首次封板时间", pd.Series(dtype=str)).fillna("150000").astype(str).str.zfill(6)
    )
    work["open_num"] = pd.to_numeric(work.get("炸板次数"), errors="coerce").fillna(0).astype(int)

    if is_cluster:
        work["rel_weight"] = 1.0
    else:
        target_canon = canonical_concept_name(label)
        ovr_maps = get_theme_override_maps()
        core_ovr_set = ovr_maps["theme_core"].get(target_canon, set())
        vrules = get_virtual_theme_rules()
        weights: list[float] = []
        for _, row_w in work.iterrows():
            code6 = normalize_code(str(row_w.get("code", "")))
            if code6 in core_ovr_set:
                weights.append(1.0)
                continue
            vm = match_virtual_themes_for_stock(code6, str(row_w.get("名称", "") or ""), vrules)
            if target_canon in vm:
                weights.append(vm[target_canon])
                continue
            c_list = _split_concepts(row_w.get("concepts"))
            p_set = set(_split_concepts(row_w.get("precise_concepts")))
            h_list = _parse_hot_concepts_list(row_w.get("hot_concepts"))
            raw_top = str(row_w.get("top_hot_concept", "") or "").strip() if pd.notna(row_w.get("top_hot_concept")) else ""
            top_h = canonical_concept_name(raw_top) if raw_top else ""
            weights.append(
                _calc_concept_weight(
                    target_canon,
                    all_concepts=c_list,
                    precise_set=p_set,
                    hot_list=h_list,
                    top_hot=top_h,
                    sw1=row_w.get("sw1", ""),
                    sw2=row_w.get("sw2", ""),
                )
            )
        work["rel_weight"] = weights
    work["is_core_match"] = work["rel_weight"] >= 0.55

    prior_zt_map = _prior_zt_counts_5d(trade_date)

    def _make_card(r: pd.Series, role: str, sub_tags: list[str], status: str = "涨停") -> StockRoleCard:
        driver = _detect_primary_driver(r, label, active_theme_scores)
        tags = list(sub_tags)
        if not is_cluster:
            code6 = normalize_code(str(r.get("code", "")))
            core_ovr_set = get_theme_override_maps()["theme_core"].get(canonical_concept_name(label), set())
            if code6 in core_ovr_set:
                tags.append("人工锚定核心")
            elif float(r.get("rel_weight", 1.0)) < 0.40:
                tags.append("跨界蹭概念")
            if driver and driver != label:
                tags.append(f"主驱动:{driver}")
        seal_raw = pd.to_numeric(r.get("封板资金"), errors="coerce")
        seal_yi = round(float(seal_raw) / 1e8, 2) if (status == "涨停" and pd.notna(seal_raw) and float(seal_raw) > 0) else None
        return StockRoleCard(
            trade_date=trade_date,
            concept=label,
            code=str(r.get("code", "")),
            name=str(r.get("名称", "")),
            role=role,
            sub_tags=tags,
            status=status,
            lb_days=int(r.get("lb_num", 0)),
            pct_chg=float(r.get("pct_num", 0.0)),
            amount_yi=float(r.get("amt_yi", 0.0)),
            float_mv_yi=float(r.get("mv_yi", 0.0)),
            turnover_pct=float(r.get("turn_pct", 0.0)),
            first_seal_time=str(r.get("seal_str", "")),
            open_times=int(r.get("open_num", 0)),
            sw3=str(r.get("sw3", "") or "") if pd.notna(r.get("sw3")) else "",
            action_hint=_build_action_hint(role, theme_stage, tags),
            primary_driver=driver,
            seal_amount_yi=seal_yi,
        )

    # 1. 连板总龙头（空间龙）：主板高连板 + 兼容 20cm/30cm 高弹性领涨龙
    core_work = work[work["is_core_match"]]
    sl_pool = core_work if len(core_work) >= 2 else work
    max_lb = int(sl_pool["lb_num"].max())
    min_sl_lb = 1 if theme_stage == "启动期" else int(sl_cfg.get("min_lb_days", 2))
    is_post_peak_low_lb = (theme_stage in ("分化期", "退潮期")) and (peak_lb_recent >= 5) and (max_lb <= 3)
    space_codes: set[str] = set()
    assigned_codes: set[str] = set()
    if max_lb >= min_sl_lb and not is_post_peak_low_lb:
        top_lb_df = sl_pool[sl_pool["lb_num"] == max_lb].sort_values(
            ["is_core_match", "amt_yi", "seal_str"], ascending=[False, False, True]
        )
        for idx_i, (_, r) in enumerate(top_lb_df.head(2).iterrows()):
            tags = [f"{max_lb}连板高度龙" if idx_i == 0 else f"并行{max_lb}板双龙"]
            if float(r["turn_pct"]) < 3.0 and str(r["seal_str"]) <= "093005":
                tags.append("缩量一字")
            elif float(r["amt_yi"]) >= 30.0:
                tags.append("大容量换手龙")
            result.space_leaders.append(_make_card(r, "连板总龙头", tags))
            cd = str(r["code"])
            space_codes.add(cd)
            assigned_codes.add(cd)

    # 1b. 兼容 20cm/30cm 弹性空间龙（创业板/科创板/北交所连板，或近5日多板反包大票）
    elastic_df = work[
        (~work["code"].isin(space_codes))
        & work["code"].astype(str).map(is_elastic_board)
        & (work["pct_num"] >= 19.0)
    ].copy()
    if not elastic_df.empty:
        elastic_df["prior_5d"] = elastic_df["code"].astype(str).map(lambda c: prior_zt_map.get(c, 0))
        elastic_leaders = elastic_df[
            (elastic_df["lb_num"] >= 2)
            | (elastic_df["prior_5d"] >= 1)
            | (elastic_df["amt_yi"] >= 15.0)
            | ((theme_stage == "启动期") & (elastic_df["seal_str"] <= "103000"))
        ].sort_values(["lb_num", "prior_5d", "amt_yi"], ascending=[False, False, False])
        for _, r in elastic_leaders.head(1).iterrows():
            tags = ["20cm/30cm弹性龙"]
            if int(r["prior_5d"]) >= 1 and int(r["lb_num"]) == 1:
                tags.append("高弹性反包")
            result.space_leaders.append(_make_card(r, "连板总龙头", tags))
            cd = str(r["code"])
            space_codes.add(cd)
            assigned_codes.add(cd)

    # 2. 趋势中军（容量核心）：当日涨停或昨日涨停今日强承接的大容量标
    min_tp_amt = float(tp_cfg.get("min_amount_yi", 25.0))
    min_tp_mv = float(tp_cfg.get("min_mv_yi", 120.0))
    top_n_tp = int(tp_cfg.get("top_n_per_theme", 2))

    pillar_candidates: list[tuple[float, StockRoleCard]] = []
    zt_big = work[(work["amt_yi"] >= min_tp_amt) & (work["mv_yi"] >= min_tp_mv)]
    for _, r in zt_big.iterrows():
        cd = str(r["code"])
        if cd in assigned_codes:
            for existing in result.space_leaders:
                if existing.code == cd and "兼任中军" not in existing.sub_tags:
                    existing.sub_tags.append("兼任中军")
            continue
        tags = ["百亿级中军" if float(r["amt_yi"]) >= 80.0 else "容量中军"]
        pillar_candidates.append((float(r["amt_yi"]), _make_card(r, "趋势中军", tags, status="涨停")))

    zt_code_set = set(work["code"].astype(str).tolist())
    if not prev_sub.empty:
        for _, r in prev_sub.iterrows():
            code = str(r.get("code", ""))
            if code in zt_code_set:
                continue
            amt_yi = round(_num(r.get("成交额")) / 1e8, 2)
            mv_yi = round(_num(r.get("流通市值")) / 1e8, 2)
            pct = round(_num(r.get("涨跌幅")), 2)
            prev_lb = int(_num(r.get("昨日连板数"), 1))
            is_std_pillar = amt_yi >= min_tp_amt and mv_yi >= min_tp_mv and pct >= -2.0
            is_broken_leader = (
                (prev_lb >= 3 and amt_yi >= 10.0 and pct >= -2.0)
                or (prev_lb >= 2 and amt_yi >= 15.0 and pct >= 3.0)
            )
            if is_std_pillar or is_broken_leader:
                if is_std_pillar:
                    tags = ["百亿趋势承接" if amt_yi >= 80.0 else "大容量趋势承接"]
                else:
                    tags = [f"昨{prev_lb}板断板反核承接" if pct >= 5.0 else f"昨{prev_lb}板断板强承接"]
                driver = _detect_primary_driver(r, label, active_theme_scores)
                if not is_cluster and driver and driver != label:
                    tags.append(f"主驱动:{driver}")
                card = StockRoleCard(
                    trade_date=trade_date,
                    concept=label,
                    code=code,
                    name=str(r.get("名称", "")),
                    role="趋势中军",
                    sub_tags=tags,
                    status="昨涨停续强" if pct >= 0 else "分歧抗跌",
                    lb_days=0,
                    pct_chg=pct,
                    amount_yi=amt_yi,
                    float_mv_yi=mv_yi,
                    turnover_pct=round(_num(r.get("换手率")), 2),
                    first_seal_time="",
                    open_times=0,
                    sw3=str(r.get("sw3", "") or "") if pd.notna(r.get("sw3")) else "",
                    action_hint=_build_action_hint("趋势中军", theme_stage, tags),
                    primary_driver=driver,
                )
                pillar_candidates.append((amt_yi + (prev_lb * 8.0 if is_broken_leader else 0.0), card))

    pillar_candidates.sort(key=lambda x: x[0], reverse=True)
    seen_tp: set[str] = set()
    for _, card in pillar_candidates:
        if card.code in seen_tp:
            continue
        seen_tp.add(card.code)
        result.trend_pillars.append(card)
        assigned_codes.add(card.code)
        if len(result.trend_pillars) >= top_n_tp:
            break

    # 3. 日内先锋（身位 / 助攻龙）：优先早盘 09:45 前封板或高位梯队；若启动板块无 09:45 前封板，取板块最先封板的 1~2 只先手标
    early_cutoff = str(ip_cfg.get("early_seal_time", "094500"))
    good_turn = float(ip_cfg.get("good_turnover_min_pct", 3.0))
    max_opens = int(ip_cfg.get("max_open_times", 2))

    pioneer_df = work[
        (~work["code"].isin(assigned_codes))
        & (
            ((work["seal_str"] <= early_cutoff) & (work["open_num"] <= max_opens))
            | ((max_lb >= 3) & (work["lb_num"] == max_lb - 1))
            | (is_cluster & (work["lb_num"] >= 2))
        )
    ].sort_values(["is_core_match", "lb_num", "seal_str", "amt_yi"], ascending=[False, False, True, False])

    pioneer_rows = list(pioneer_df.head(4 if is_cluster else 3).iterrows())
    pioneer_codes = {str(r["code"]) for _, r in pioneer_rows}
    if not is_cluster and len(pioneer_rows) < 2:
        rem_early = work[
            (~work["code"].isin(assigned_codes | pioneer_codes))
            & (work["seal_str"] <= "103000")
            & (work["open_num"] <= max_opens)
        ].sort_values(["is_core_match", "seal_str", "lb_num", "amt_yi"], ascending=[False, True, False, False])
        for _, r in rem_early.head(2 - len(pioneer_rows)).iterrows():
            pioneer_rows.append((_, r))
            pioneer_codes.add(str(r["code"]))

    for _, r in pioneer_rows:
        tags = []
        if int(r["lb_num"]) >= 2:
            tags.append(f"{int(r['lb_num'])}板梯队先锋")
        if str(r["seal_str"]) <= "103000":
            tags.append(f"早盘先锋({str(r['seal_str'])[:4]})")
        if float(r["turn_pct"]) < good_turn and str(r["seal_str"]) <= "093005":
            tags.append("缩量一字")
        else:
            tags.append("换手封板")
        result.intraday_pioneers.append(_make_card(r, "日内先锋", tags))
        assigned_codes.add(str(r["code"]))

    # 4. 补涨龙头（高低切换龙）：仅当板块内存在真实高度差（max_lb>=2 且候选低于当前最高板）才区分，全1板日不强分补涨
    allow_catchup = (max_lb >= 2) and (
        (theme_stage in ("高潮期", "分化期", "退潮期")) or (peak_lb_recent >= 4) or (max_lb >= 4)
    )
    if allow_catchup:
        max_cu_lb = min(int(cu_cfg.get("max_lb_days", 4)), max_lb - 1)
        max_prior_5d = int(cu_cfg.get("max_prior_zt_5d", 1))
        max_cu_mv = float(cu_cfg.get("max_mv_yi", 200.0))

        cu_candidates = work[
            (~work["code"].isin(assigned_codes))
            & (work["lb_num"] <= max_cu_lb)
            & (work["mv_yi"] <= max_cu_mv)
        ].copy()
        cu_candidates["prior_zt_5d"] = cu_candidates["code"].astype(str).map(
            lambda c: prior_zt_map.get(c, 0)
        )
        cu_candidates = cu_candidates[
            (cu_candidates["prior_zt_5d"] <= max_prior_5d)
            | ((cu_candidates["lb_num"] >= 2) & (cu_candidates["lb_num"] <= 3) & (cu_candidates["prior_zt_5d"] <= 2))
        ].sort_values(["is_core_match", "lb_num", "amt_yi", "seal_str"], ascending=[False, False, False, True])

        for _, r in cu_candidates.head(3).iterrows():
            code = str(r["code"])
            tags = [f"低位新起{int(r['lb_num'])}板"]
            result.catchup_leaders.append(_make_card(r, "补涨龙头", tags))
            assigned_codes.add(code)

    # 5. 梯队涨停（补齐同题材其余全部涨停股，保证第四部分与连板天梯图同题材涨停标的 100% 对应，无遗漏）
    if not is_cluster:
        rem_zt = work[~work["code"].isin(assigned_codes)].sort_values(
            ["is_core_match", "lb_num", "seal_str", "amt_yi"], ascending=[False, False, True, False]
        )
        for _, r in rem_zt.iterrows():
            code = str(r["code"])
            tags = ["20cm/30cm弹性涨停" if is_elastic_board(code) else "同题材涨停梯队"]
            if float(r["turn_pct"]) < good_turn and str(r["seal_str"]) <= "093005":
                tags.append("缩量一字")
            elif float(r["amt_yi"]) >= 15.0:
                tags.append("大额封板")
            result.follow_ups.append(_make_card(r, "梯队涨停", tags))
            assigned_codes.add(code)

    return result


def analyze_theme_roles(
    trade_date: str,
    concept_name: str,
    *,
    theme_stage: str = "观察期",
    peak_lb_recent: int = 0,
    rules: dict[str, Any] | None = None,
    active_theme_scores: dict[str, float] | None = None,
    merged_aliases: list[str] | None = None,
) -> ThemeRoleAnalysis:
    """对指定单一细分题材拆解当日角色 + 退潮警示（与第三部分合并别名、科技亲和度、人工名单及天梯图保持完全一致）。"""
    full_cfg = rules or load_leader_rules()
    zt_df = _load_pool(trade_date, "zt_pool.parquet")
    prev_df = _load_pool(trade_date, "prev_zt_pool.parquet")

    canon_c = canonical_concept_name(concept_name)
    alias_set = {canon_c} | {canonical_concept_name(a) for a in (merged_aliases or []) if str(a).strip()}
    ovr = get_theme_override_maps()
    core_codes = ovr["theme_core"].get(canon_c, set())
    excl_map = ovr["theme_exclude"]
    excl_codes = excl_map.get(canon_c, set())
    require_tech = canon_c in TECH_AFFINITY_CONCEPTS
    vrules = get_virtual_theme_rules()
    vnames = {vr["name"] for vr in vrules}

    def _match_theme(df: pd.DataFrame) -> pd.DataFrame:
        if df.empty:
            return pd.DataFrame()
        keep_idx = []
        for idx_r, r in df.iterrows():
            cd = normalize_code(str(r.get("code", "")))
            if cd in excl_codes:
                continue
            if cd in core_codes:
                keep_idx.append(idx_r)
                continue
            eff_aliases = {a for a in alias_set if cd not in excl_map.get(a, set())}
            vm = match_virtual_themes_for_stock(cd, str(r.get("名称", "") or ""), vrules) if (eff_aliases & vnames) else {}
            if not eff_aliases or (not _has_concept(r.get("concepts"), eff_aliases) and not (set(vm) & eff_aliases)):
                continue
            if require_tech:
                h_list = _parse_hot_concepts_list(r.get("hot_concepts"))
                if not is_tech_affinity_stock(r.get("sw1"), r.get("sw2"), h_list):
                    continue
            keep_idx.append(idx_r)
        return df.loc[keep_idx].copy() if keep_idx else pd.DataFrame()

    dt_df = _load_pool(trade_date, "dt_pool.parquet")
    dt_sub = _match_theme(dt_df)
    prev_sub = _match_theme(prev_df)
    weak_alerts = _collect_weak_alerts(
        trade_date=trade_date, label=concept_name, dt_sub=dt_sub, prev_sub=prev_sub, rules=full_cfg
    )
    sub_zt = _match_theme(zt_df)
    return _extract_roles_from_subsets(
        trade_date=trade_date,
        label=concept_name,
        sub_zt=sub_zt,
        prev_sub=prev_sub,
        weak_alerts=weak_alerts,
        theme_stage=theme_stage,
        peak_lb_recent=peak_lb_recent,
        full_cfg=full_cfg,
        is_cluster=False,
        active_theme_scores=active_theme_scores,
    )


def analyze_cluster_roles(
    trade_date: str,
    cluster_name: str,
    cluster_cfg: dict[str, Any],
    *,
    theme_stage: str = "观察期",
    peak_lb_recent: int = 0,
    rules: dict[str, Any] | None = None,
) -> ThemeRoleAnalysis:
    """对大主线题材簇（如泛消费）拆解当日四类角色 + 退潮警示。"""
    full_cfg = rules or load_leader_rules()
    zt_df = _load_pool(trade_date, "zt_pool.parquet")
    prev_df = _load_pool(trade_date, "prev_zt_pool.parquet")
    dt_df = _load_pool(trade_date, "dt_pool.parquet")

    ovr_maps = get_theme_override_maps()
    dt_sub = (
        dt_df[dt_df.apply(lambda r: _match_cluster_row(r, cluster_cfg, cluster_name=cluster_name, ovr_maps=ovr_maps), axis=1)].drop_duplicates(subset=["code"])
        if not dt_df.empty
        else pd.DataFrame()
    )
    prev_sub = (
        prev_df[prev_df.apply(lambda r: _match_cluster_row(r, cluster_cfg, cluster_name=cluster_name, ovr_maps=ovr_maps), axis=1)].drop_duplicates(subset=["code"])
        if not prev_df.empty
        else pd.DataFrame()
    )
    weak_alerts = _collect_weak_alerts(
        trade_date=trade_date, label=cluster_name, dt_sub=dt_sub, prev_sub=prev_sub, rules=full_cfg
    )
    sub_zt = (
        zt_df[zt_df.apply(lambda r: _match_cluster_row(r, cluster_cfg, cluster_name=cluster_name, ovr_maps=ovr_maps), axis=1)].drop_duplicates(subset=["code"]).copy()
        if not zt_df.empty
        else pd.DataFrame()
    )
    return _extract_roles_from_subsets(
        trade_date=trade_date,
        label=cluster_name,
        sub_zt=sub_zt,
        prev_sub=prev_sub,
        weak_alerts=weak_alerts,
        theme_stage=theme_stage,
        peak_lb_recent=peak_lb_recent,
        full_cfg=full_cfg,
        is_cluster=True,
    )


def attach_intraday_to_analysis(
    analysis: ThemeRoleAnalysis,
    ctx: IntradayContext,
    *,
    theme_stage: str,
) -> ThemeRoleAnalysis:
    """为角色拆解结果中的每张个股卡片挂载当日 1 分钟分时画像（含预留的次日预案字段）。"""
    if not ctx.available:
        return analysis
    for card in analysis.all_cards:
        card.intraday = analyze_stock_intraday(
            ctx,
            code=card.code,
            pct_chg=card.pct_chg,
            status=card.status,
            role=card.role,
            theme_stage=theme_stage,
            lb_days=card.lb_days,
            turnover_pct=card.turnover_pct,
            open_times=card.open_times,
            first_seal_time=card.first_seal_time,
        )
    return analysis
