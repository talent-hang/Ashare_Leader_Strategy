"""集中管理项目路径与 YAML 配置加载，消除各模块重复的路径硬编码。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = PROJECT_ROOT / "config"
DATA_DIR = PROJECT_ROOT / "data"
RESULTS_DIR = PROJECT_ROOT / "results"
LOGS_DIR = PROJECT_ROOT / "logs"
WEB_DIR = PROJECT_ROOT / "web"

# 数据层两级划分：
# 1) reference/: 低频/静态参考维表（代码、申万行业、概念归属、概念体量、交易日历，按月/季更新）
# 2) daily/:     高频/每日动态事实表（每日涨跌停生态、题材热度、1分钟分时、情绪序列）
DATA_REF_DIR = DATA_DIR / "reference"
DATA_DAILY_DIR = DATA_DIR / "daily"

TRADE_CALENDAR_PATH = DATA_REF_DIR / "trade_calendar.parquet"
STOCK_TAXONOMY_PATH = DATA_REF_DIR / "stock_taxonomy.parquet"
CONCEPT_META_PATH = DATA_REF_DIR / "concept_meta.parquet"
INDICES_KLINE_PATH = DATA_REF_DIR / "indices_kline.parquet"

MARKET_STATS_PATH = DATA_DAILY_DIR / "daily_market_stats.parquet"
DAILY_BOARDS_DIR = DATA_DAILY_DIR / "boards"
DAILY_THEMES_DIR = DATA_DAILY_DIR / "themes"
DAILY_INTRADAY_DIR = DATA_DAILY_DIR / "intraday"
DAILY_CACHE_DIR = DATA_DAILY_DIR / "raw_cache"


def load_yaml_config(filename: str) -> dict[str, Any]:
    """加载 config/ 目录下的 YAML 配置文件。"""
    path = CONFIG_DIR / filename
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def load_collector_config(config_path: Path | None = None) -> dict[str, Any]:
    if config_path is not None:
        with config_path.open("r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    return load_yaml_config("collector.yaml")


def load_cycle_rules(config_path: Path | None = None) -> dict[str, Any]:
    if config_path is not None:
        with config_path.open("r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    return load_yaml_config("cycle_rules.yaml")


def load_leader_rules(config_path: Path | None = None) -> dict[str, Any]:
    if config_path is not None:
        with config_path.open("r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    return load_yaml_config("leader_rules.yaml")


def load_theme_overrides(config_path: Path | None = None) -> dict[str, Any]:
    if config_path is not None:
        with config_path.open("r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    return load_yaml_config("theme_overrides.yaml")


def load_theme_taxonomy(config_path: Path | None = None) -> dict[str, Any]:
    if config_path is not None:
        with config_path.open("r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    return load_yaml_config("theme_taxonomy.yaml")
