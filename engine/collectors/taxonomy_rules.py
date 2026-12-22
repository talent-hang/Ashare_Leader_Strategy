"""题材分类规则、词典映射与个股相关性权重计算（配置驱动，读取 config/theme_taxonomy.yaml）。"""

from __future__ import annotations

import re
from typing import Any

import pandas as pd

from ..paths import load_theme_overrides, load_theme_taxonomy
from .utils import normalize_code

_RAW_RULES = load_theme_taxonomy() or {}

_NOISE_EXACT: set[str] = set(_RAW_RULES.get("noise_exact") or [])
_NOISE_PATTERNS: list[re.Pattern[str]] = [
    re.compile(str(p)) for p in (_RAW_RULES.get("noise_patterns") or [])
]

BROAD_CONCEPTS: set[str] = set(_RAW_RULES.get("broad_concepts") or [])
CONCEPT_CANONICAL_ALIAS: dict[str, str] = {
    str(k): str(v) for k, v in (_RAW_RULES.get("canonical_alias") or {}).items()
}
CONCEPT_THS_ALIAS: dict[str, str] = {
    str(k): str(v) for k, v in (_RAW_RULES.get("ths_alias") or {}).items()
}
TECH_AFFINITY_CONCEPTS: set[str] = set(_RAW_RULES.get("tech_affinity_concepts") or [])
_TECH_SW1: set[str] = set(_RAW_RULES.get("tech_sw1") or [])
_TECH_SW2: set[str] = set(_RAW_RULES.get("tech_sw2") or [])
_TECH_HOT_KEYWORDS: set[str] = set(_RAW_RULES.get("tech_hot_keywords") or [])
CONCEPT_HOT_SUPPORT: dict[str, set[str]] = {
    str(k): set(v or []) for k, v in (_RAW_RULES.get("hot_support") or {}).items()
}


def is_valid_concept(name: str) -> bool:
    """判断标签是否为有效题材概念（过滤地域/风格/指数/异动/财务噪音）。"""
    s = name.strip()
    if not s or len(s) <= 1:
        return False
    if s in _NOISE_EXACT:
        return False
    return not any(pat.search(s) for pat in _NOISE_PATTERNS)


def canonical_concept_name(name: str) -> str:
    """将同义/简写概念名归一化为标准名称，避免同一题材分裂计票。"""
    s = name.strip()
    return CONCEPT_CANONICAL_ALIAS.get(s, s)


def is_tech_affinity_stock(
    sw1: Any,
    sw2: Any,
    hot_list: list[tuple[str, int]] | None = None,
) -> bool:
    """判断个股是否具备科技/算力/信息安全主业或东财热词亲和性。"""
    s1 = str(sw1 or "").strip() if pd.notna(sw1) else ""
    s2 = str(sw2 or "").strip() if pd.notna(sw2) else ""
    if s1 in _TECH_SW1 or s2 in _TECH_SW2:
        return True
    if hot_list:
        max_heat = max((sc for _, sc in hot_list), default=0)
        for idx, (nm, sc) in enumerate(hot_list[:4]):
            if nm in _TECH_HOT_KEYWORDS and (
                idx == 0 or max_heat == 0 or (sc / max_heat) >= 0.35
            ):
                return True
    return False


def _split_concepts(val: Any) -> list[str]:
    if pd.isna(val) or not str(val).strip():
        return []
    seen: set[str] = set()
    out: list[str] = []
    for raw in str(val).split("|"):
        s = raw.strip()
        if not s or not is_valid_concept(s):
            continue
        canon = canonical_concept_name(s)
        if canon not in seen:
            seen.add(canon)
            out.append(canon)
    return out


def _parse_hot_concepts_list(val: Any) -> list[tuple[str, int]]:
    """解析 '概念名:热度|...' 列表，保留热度值用于识别真正的主驱动题材。"""
    if pd.isna(val) or not str(val).strip():
        return []
    out: list[tuple[str, int]] = []
    seen: set[str] = set()
    for item in str(val).split("|"):
        parts = item.split(":")
        name = parts[0].strip()
        if not name or not is_valid_concept(name):
            continue
        canon = canonical_concept_name(name)
        try:
            score = int(float(parts[1])) if len(parts) > 1 and parts[1].strip() else 0
        except ValueError:
            score = 0
        if canon not in seen:
            seen.add(canon)
            out.append((canon, score))
    return out


def get_theme_override_maps() -> dict[str, dict[str, set[str]]]:
    """解析 config/theme_overrides.yaml 为按概念/题材簇索引的 6 位代码集合。"""
    raw = load_theme_overrides() or {}

    def _parse_group(section_key: str) -> dict[str, set[str]]:
        out: dict[str, set[str]] = {}
        sec = raw.get(section_key) or {}
        if not isinstance(sec, dict):
            return out
        for name, items in sec.items():
            cname = canonical_concept_name(str(name))
            codes: set[str] = set()
            for it in (items or []):
                c_raw = it.get("code", "") if isinstance(it, dict) else it
                c = normalize_code(str(c_raw or ""))
                if c.isdigit() and len(c) == 6:
                    codes.add(c)
            if codes:
                out[cname] = out.get(cname, set()) | codes
        return out

    return {
        "theme_core": _parse_group("theme_core_stocks"),
        "theme_exclude": _parse_group("theme_exclude_stocks"),
        "cluster_core": _parse_group("cluster_core_stocks"),
        "cluster_exclude": _parse_group("cluster_exclude_stocks"),
    }


def _calc_concept_weight(
    concept: str,
    *,
    all_concepts: list[str],
    precise_set: set[str],
    hot_list: list[tuple[str, int]],
    top_hot: str,
    sw1: Any = "",
    sw2: Any = "",
) -> float:
    """估算单只股票与指定概念的驱动相关性权重（0.15 ~ 1.0），结合东财热词与行业亲和度防蹭概念失真。"""
    if concept in TECH_AFFINITY_CONCEPTS and not is_tech_affinity_stock(sw1, sw2, hot_list):
        return 0.15

    if top_hot and concept == top_hot:
        return 1.0

    if hot_list:
        max_heat = max((sc for _, sc in hot_list), default=0)
        heat_map = dict(hot_list)
        if concept in heat_map:
            sc = heat_map[concept]
            rel = (sc / max_heat) if max_heat > 0 else 0.0
            rank_idx = next((idx for idx, (nm, _) in enumerate(hot_list) if nm == concept), 99)
            if rel >= 0.45 or rank_idx == 0:
                return 1.0
            if rel >= 0.20 or (rank_idx <= 2 and (max_heat == 0 or rel >= 0.12)):
                return 0.65
            return 0.25
        support_set = CONCEPT_HOT_SUPPORT.get(concept)
        if support_set:
            for nm, sc in hot_list[:5]:
                rel = (sc / max_heat) if max_heat > 0 else 0.0
                if nm in support_set and (rel >= 0.20 or nm == hot_list[0][0]):
                    return 0.70
        return 0.20

    n_c = len(all_concepts)
    if concept in precise_set:
        return 0.85 if n_c <= 8 else (0.60 if n_c <= 12 else 0.30)
    if n_c <= 5:
        return 0.80
    if n_c <= 10:
        return 0.50
    return 0.20
