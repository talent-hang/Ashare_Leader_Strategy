"""情绪周期到仓位上限与风控策略的映射模块。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .paths import load_cycle_rules
from .sentiment_cycle import MarketSentiment, ThemeCycleStatus


@dataclass
class PositionAdvice:
    trade_date: str
    market_stage: str
    sentiment_score: float
    max_total_position_pct: int
    max_single_position_pct: int
    stance: str
    allowed_roles: list[str]
    avoid_warning: str
    risk_overrides: list[str] = field(default_factory=list)


def advise_position(
    market_sentiment: MarketSentiment,
    *,
    primary_theme_cycle: ThemeCycleStatus | None = None,
    core_weak_alerts_count: int = 0,
    rules: dict[str, Any] | None = None,
) -> PositionAdvice:
    """结合全市场情绪周期 + 核心主线阶段 + 核心退潮警示，生成当日仓位上限与攻防纪律。"""
    cfg = (rules or load_cycle_rules()).get("position_matrix", {})
    stage = market_sentiment.stage
    base = cfg.get(
        stage,
        {
            "max_total_position_pct": 30,
            "max_single_position_pct": 10,
            "stance": "谨慎观察",
            "allowed_roles": ["日内先锋"],
            "avoid": "控制回撤",
        },
    )

    max_total = int(base.get("max_total_position_pct", 30))
    max_single = int(base.get("max_single_position_pct", 10))
    stance = str(base.get("stance", ""))
    allowed_roles = list(base.get("allowed_roles", []))
    avoid = str(base.get("avoid", ""))
    overrides: list[str] = []

    # 规则叠加 1：若主线已进入退潮期或出现多只核心大面/跌停，主动压降仓位上限
    if primary_theme_cycle and primary_theme_cycle.stage == "退潮期":
        if max_total > 25:
            max_total = 25
            max_single = min(max_single, 10)
            overrides.append(
                f"核心主线「{primary_theme_cycle.concept}」进入退潮期，总仓位上限强制压降至 {max_total}%"
            )

    if core_weak_alerts_count >= 2:
        max_total = max(10, max_total - 15)
        max_single = min(max_single, 10)
        overrides.append(
            f"监测到主线内 {core_weak_alerts_count} 只核心标的大面/跌停，触发风控减仓修正（上限→{max_total}%）"
        )

    # 规则叠加 2：大盘偏暖/火热且核心主线发酵，允许小幅提高聚焦度
    if (
        stage in ("活跃", "火热")
        and primary_theme_cycle
        and primary_theme_cycle.stage == "发酵期"
        and core_weak_alerts_count == 0
    ):
        max_total = min(80, max_total + 10)
        overrides.append(
            f"大盘温度「{stage}」且核心主线「{primary_theme_cycle.concept}」发酵，可适度聚焦至 {max_total}%"
        )

    return PositionAdvice(
        trade_date=market_sentiment.trade_date,
        market_stage=stage,
        sentiment_score=market_sentiment.score,
        max_total_position_pct=max_total,
        max_single_position_pct=max_single,
        stance=stance,
        allowed_roles=allowed_roles,
        avoid_warning=avoid,
        risk_overrides=overrides,
    )
