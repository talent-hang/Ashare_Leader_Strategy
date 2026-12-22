"""采集层公共工具：路径管理、配置读取、日志、代码标准化、重试与 Parquet/CSV 双写。"""

from __future__ import annotations

import logging
import socket
import time
from pathlib import Path
from typing import Any, Callable, TypeVar

import pandas as pd

from ..paths import (
    CONFIG_DIR,
    DATA_DIR,
    LOGS_DIR,
    PROJECT_ROOT,
    load_collector_config,
)

T = TypeVar("T")


class NetworkOfflineError(ConnectionError):
    """电脑未联网或无法连接行情服务器时抛出，防止覆盖本地缓存。"""


def check_network_connectivity(
    hosts: tuple[tuple[str, int], ...] = (
        ("push2ex.eastmoney.com", 443),
        ("qt.gtimg.cn", 443),
    ),
    timeout_sec: float = 3.0,
) -> bool:
    """快速检测行情数据源是否可达（至少一个主数据源可建连即返回 True）。"""
    for host, port in hosts:
        try:
            with socket.create_connection((host, port), timeout=timeout_sec):
                return True
        except OSError:
            continue
    return False


def setup_logger(name: str, log_date: str) -> logging.Logger:
    """初始化同时输出到控制台和按日日志文件的 logger。"""
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(name)
    logger.setLevel(logging.INFO)
    if logger.handlers:
        return logger

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-7s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    file_handler = logging.FileHandler(
        LOGS_DIR / f"collector_{log_date}.log", encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)
    return logger


def normalize_code(code: Any) -> str:
    """将股票代码统一为 6 位数字字符串（如 '000001'）。"""
    s = str(code).strip().lower()
    for prefix in ("sh", "sz", "bj"):
        if s.startswith(prefix):
            s = s[2:]
            break
    if "." in s:
        s = s.split(".")[0]
    return s.zfill(6) if s.isdigit() else s


def to_prefixed_symbol(code: Any) -> str:
    """将 6 位股票代码转为带市场前缀格式（sh/sz/bj + 6位代码）。"""
    s = str(code).strip().lower()
    if s.startswith(("sh", "sz", "bj")) and len(s) == 8:
        return s
    c = normalize_code(s)
    if c.startswith(("6", "9")):
        # 92xxxx 为北交所新号段，90xxxx 为沪B
        if c.startswith("92"):
            return f"bj{c}"
        return f"sh{c}"
    if c.startswith(("0", "3", "2")):
        return f"sz{c}"
    if c.startswith(("4", "8")):
        return f"bj{c}"
    return f"sz{c}"


def is_elastic_board(code: str) -> bool:
    """判断是否属于 20cm/30cm 弹性板块（创业板/科创板/北交所）。"""
    c = normalize_code(code)
    return c.startswith(("300", "301", "688", "689", "4", "8", "92"))


def call_with_retry(
    fn: Callable[[], T],
    *,
    max_retries: int = 3,
    backoff_sec: float = 2.0,
    logger: logging.Logger | None = None,
    label: str = "",
) -> T:
    """带指数退避的重试封装。"""
    last_err: Exception | None = None
    for attempt in range(1, max_retries + 1):
        try:
            return fn()
        except Exception as exc:
            last_err = exc
            err_name = type(exc).__name__
            # 东财 push2 限流直接抛出，避免反复请求延长封禁
            if "Push2RateLimitError" in err_name:
                if logger:
                    logger.warning("%s 触发东财 push2 限流，立即停止重试", label)
                raise
            if attempt < max_retries:
                sleep_s = backoff_sec * attempt
                if logger:
                    logger.warning(
                        "%s 第 %d/%d 次失败 (%s: %s)，%.1fs 后重试",
                        label,
                        attempt,
                        max_retries,
                        err_name,
                        exc,
                        sleep_s,
                    )
                time.sleep(sleep_s)
    assert last_err is not None
    raise last_err


def save_dataframe(
    df: pd.DataFrame,
    parquet_path: Path,
    *,
    export_csv: bool = False,
) -> Path:
    """以 Parquet 为主保存 DataFrame，按需同步导出 UTF-8-SIG CSV 便于 Excel 查看。"""
    parquet_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(parquet_path, index=False)
    if export_csv:
        csv_path = parquet_path.with_suffix(".csv")
        df.to_csv(csv_path, index=False, encoding="utf-8-sig")
    return parquet_path


def to_numeric_safe(series: pd.Series) -> pd.Series:
    """安全转为数值列，无法解析的值转为 NaN。"""
    return pd.to_numeric(series, errors="coerce")
