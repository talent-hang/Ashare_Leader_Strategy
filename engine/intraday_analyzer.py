"""1 分钟分时特征提取与次日交易策略预案引擎。

基于阶段二落盘的 data/intraday/{date}/all_stocks_1m.parquet 与 all_indices_1m.parquet，
提炼短线实战最核心的盘口与分时维度：
1. 开盘定位与早盘 3 分钟资金强度
2. 分时形态识别（缩量一字 / T字换手 / 高开秒板 / 深水反核 / 洗盘上板 / 午后强攻 / 尾盘偷袭 / 均线强承接等）
3. 分时均价线 (VWAP) 承接占比
4. 首次触板后的最大回撤（检验封板硬度与承接力）
5. 与大盘指数（上证/创业板）分时共振或逆势破局度
6. 综合分时质量分 (0~100) + 次日可执行交易预案（竞价锚点 / 买点触发 / 放弃红线）
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from .collectors.utils import is_elastic_board, to_prefixed_symbol
from .paths import DAILY_INTRADAY_DIR


@dataclass
class IntradayProfile:
    symbol: str
    code: str
    trade_date: str
    has_data: bool
    bars_count: int = 0
    open_pct: float | None = None
    high_pct: float | None = None
    low_pct: float | None = None
    close_pct: float | None = None
    amplitude_pct: float | None = None
    open_3m_amount_yi: float | None = None
    open_3m_ratio_pct: float | None = None
    above_vwap_ratio_pct: float | None = None
    close_vs_vwap_pct: float | None = None
    first_touch_time: str = ""
    pullup_minutes: int | None = None
    sealed_minutes: int = 0
    max_retrace_after_touch_pct: float | None = None
    am_amount_ratio_pct: float | None = None
    tail_30m_amount_ratio_pct: float | None = None
    tail_30m_chg_pct: float | None = None
    index_resonance_tag: str = "-"
    index_move_during_pullup_pct: float | None = None
    pattern: str = "无分时数据"
    intraday_score: float | None = None
    next_day_bid_anchor: str = "-"
    next_day_entry_rule: str = "-"
    next_day_abort_rule: str = "-"


def _infer_bar_minutes(df: pd.DataFrame) -> int:
    """根据相邻 K 线时间差中位数判断分时颗粒度（1 分钟或 5 分钟）。"""
    if df is None or len(df) < 2:
        return 1
    diffs = df["datetime"].diff().dt.total_seconds().dropna() / 60.0
    pos = diffs[(diffs > 0) & (diffs <= 60.0)]
    if pos.empty:
        return 1
    return 5 if float(pos.median()) >= 4.0 else 1


class IntradayContext:
    """单日分时内存索引（优先加载 1 分钟，历史回补自动兜底 5 分钟 Parquet）。"""

    def __init__(self, trade_date: str) -> None:
        self.trade_date = trade_date
        self.stocks: dict[str, pd.DataFrame] = {}
        self.indices: dict[str, pd.DataFrame] = {}
        self._load()

    def _load(self) -> None:
        idir = DAILY_INTRADAY_DIR / self.trade_date
        s_path = idir / "all_stocks_1m.parquet"
        if not s_path.exists():
            s_path = idir / "all_stocks_5m.parquet"
        i_path = idir / "all_indices_1m.parquet"
        if not i_path.exists():
            i_path = idir / "all_indices_5m.parquet"

        if s_path.exists():
            sdf = pd.read_parquet(s_path)
            if not sdf.empty:
                sdf["datetime"] = pd.to_datetime(sdf["datetime"])
                for sym, grp in sdf.groupby("symbol"):
                    self.stocks[str(sym)] = grp.sort_values("datetime").reset_index(drop=True)

        if i_path.exists():
            idf = pd.read_parquet(i_path)
            if not idf.empty:
                idf["datetime"] = pd.to_datetime(idf["datetime"])
                for sym, grp in idf.groupby("symbol"):
                    self.indices[str(sym)] = grp.sort_values("datetime").reset_index(drop=True)

    @property
    def available(self) -> bool:
        return bool(self.stocks)

    def get_stock_df(self, code_or_symbol: str) -> pd.DataFrame:
        sym = to_prefixed_symbol(code_or_symbol)
        if sym in self.stocks:
            return self.stocks[sym]
        # 若合并表未含，尝试单票文件兜底（兼容 1m / 5m 碎片目录）
        for subdir in ("stocks", "stocks_5m"):
            p = DAILY_INTRADAY_DIR / self.trade_date / subdir / f"{sym}.parquet"
            if p.exists():
                df = pd.read_parquet(p)
                if not df.empty:
                    df["datetime"] = pd.to_datetime(df["datetime"])
                    df = df.sort_values("datetime").reset_index(drop=True)
                    self.stocks[sym] = df
                    return df
        return pd.DataFrame()

    def get_ref_index_df(self, code: str) -> pd.DataFrame:
        """创业板/科创板优先对照创业板指，主板优先对照上证指数。"""
        pref = "sz399006" if is_elastic_board(code) else "sh000001"
        if pref in self.indices:
            return self.indices[pref]
        if "sh000001" in self.indices:
            return self.indices["sh000001"]
        return pd.DataFrame()


def _clamp(val: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, val))


def _calc_index_resonance(
    idx_df: pd.DataFrame,
    start_dt: pd.Timestamp,
    end_dt: pd.Timestamp,
    is_limit_up: bool,
    close_pct: float,
) -> tuple[str, float | None]:
    """测算个股主升拉板窗口内大盘的同步涨跌幅，判定「逆势破局 / 大盘共振 / 独立强攻」。"""
    if idx_df.empty:
        return "无指数分时", None

    # 拉升窗口至少向前看 10 分钟，避免 1 分钟窗口失真
    win_start = min(start_dt, end_dt - pd.Timedelta(minutes=12))
    sub = idx_df[(idx_df["datetime"] >= win_start) & (idx_df["datetime"] <= end_dt)]
    if len(sub) < 2:
        # 一字/秒板场景，对比全天早盘前 15 分钟大盘走势（同时兼容 1m 与 5m 分时）
        sub = idx_df[idx_df["datetime"].dt.strftime("%H%M") <= "0945"]
        if len(sub) < 2:
            sub = idx_df.head(3)
    if len(sub) < 2:
        return "独立运行", None

    idx_open = float(sub["open"].iloc[0])
    idx_close = float(sub["close"].iloc[-1])
    idx_chg = round((idx_close / idx_open - 1.0) * 100.0, 2) if idx_open > 0 else 0.0

    # 同时参考大盘全天涨跌幅
    day_open = float(idx_df["open"].iloc[0])
    day_close = float(idx_df["close"].iloc[-1])
    day_chg = (day_close / day_open - 1.0) * 100.0 if day_open > 0 else 0.0

    if close_pct <= -4.0:
        if day_chg >= 0.0:
            return "逆势领跌/独立核按钮", idx_chg
        return "顺势杀跌", idx_chg

    if is_limit_up or close_pct >= 5.0:
        if idx_chg <= -0.20 or (day_chg <= -0.50 and idx_chg <= 0.05):
            return "逆势破局拉升", idx_chg
        if idx_chg >= 0.25 or (day_chg >= 0.60 and idx_chg >= 0.10):
            return "大盘共振拉升", idx_chg
        return "独立强攻", idx_chg

    if close_pct >= 0.0 and day_chg <= -0.50:
        return "逆势抗跌承接", idx_chg
    return "随大盘震荡", idx_chg


def _build_next_day_plan(
    *,
    pattern: str,
    role: str,
    theme_stage: str,
    status: str,
    lb_days: int,
    pct_chg: float,
    turnover_pct: float,
    above_vwap: float,
    max_retrace: float | None,
    resonance_tag: str,
    is_20cm: bool,
) -> tuple[str, str, str]:
    """根据（主线周期 × 个股角色 × 1分钟分时形态），生成次日竞价锚点、买点触发条件与放弃红线。"""
    if status in ("跌停", "昨涨停大面") or pattern == "水下破位/核按钮":
        return (
            "防次日低开惯性核按钮（-4%以下观望）",
            "仅观察能否放量翘板/深水强承接翻红，不主动左侧抄底",
            "次日继续低开破位且无量反抽，严格防守忌接飞刀",
        )

    if theme_stage == "退潮期":
        return (
            "退潮期防补跌，竞价需超预期高开 >= +2% 才具备弱转强观察价值",
            "仅极轻仓盯老龙/中军缩量企稳后的放量反包，不追普通冲高",
            "高开低走跌破分时均线或板块再现大票跌停，直接放弃",
        )

    # 1. 缩量一字板（如西安饮食 5 板、峨眉山A 3 板）
    if pattern == "缩量一字":
        if theme_stage == "高潮期" or lb_days >= 4:
            return (
                "持筹看封单稳定性；持币忌盲目顶一字（防高开爆量分歧）",
                "次日若开板充分换手、回踩不破均价线且承接有力再看回封/低吸",
                "开盘大幅放量下杀跌破 +3% 且无法快速回封，持筹止盈/持币放弃",
            )
        return (
            "看竞价封单额与开盘承接，若继续一字则无买点",
            "盘中炸板回踩 +5% 上方缩量企稳、再放量拉起可盯回封机会",
            "爆量炸板后长时间跌破分时均价线，放弃接力",
        )

    # 2. 高开秒板 / 早盘急拉先锋 / T字换手 / 洗盘上板（最优质的换手接力形态）
    if pattern in ("高开秒板抢筹", "早盘急拉先锋", "T字换手回封", "换手洗盘上板", "深水大长腿/反核"):
        hi_low = "+3%~+6%" if is_20cm else "+2%~+5%"
        if theme_stage in ("启动期", "发酵期"):
            return (
                f"预期正常高开 {hi_low}，竞价爆量承接不核为符合预期",
                "开盘回踩分时均价线不破、10:00 前放量再攻（或弱转强高开换手板）可择机聚焦",
                "低开水下无承接、或高开 >+7% 缩量冲高回落跌破均线，放弃追高",
            )
        return (
            f"分化/高潮次日锚定弱转强：高开 {hi_low} 且板块前排不核按钮",
            "必须等分歧换手充分、站稳分时均价线后再考虑低吸/回封，忌开盘一笔追高",
            "竞价不及预期低开、或板块总龙/中军跳水带崩，直接放弃",
        )

    # 3. 午后强攻板（如 每日互动 20cm 午后涨停）
    if pattern == "午后强攻板":
        return (
            "午后封板套利盘多，次日锚定平开至小高开（+1%~+4%）的弱转强承接",
            "若次日竞价超预期高开 +3% 以上且开盘 15 分钟稳居均价线上方，可盯弱转强晋级",
            "低开水下超过 -2% 且反弹无力过均线，说明是一日游偷袭，放弃",
        )

    # 4. 尾盘偷袭板
    if pattern == "尾盘偷袭板":
        return (
            "尾盘封板多为资金偷袭，次日低开/冲高回落概率偏高",
            "除非次日竞价强势反包高开 +3% 以上（超预期弱转强），否则只看不买",
            "平开或低开直接拉黑，严防次日核按钮兑现",
        )

    # 5. 非涨停趋势中军（如 华胜天成 / 常山北明 放量红盘）
    if role == "趋势中军" or pattern == "均线强承接(中军)":
        return (
            f"中军锚定趋势承接（今日均线占比 {above_vwap:.0f}%），平开至小高开最佳",
            "分时回踩均价线或 5 日线缩量企稳、板块回流时低吸，忌拉高 7%+ 追涨",
            "放量跌破分时均价线且跌幅扩大至 -4% 以下，中军走弱即全板块防守信号",
        )

    # 6. 盘中分歧回封 / 冲高回落
    if pattern == "盘中分歧回封":
        return (
            "今日换手分歧已释放，次日锚定弱转强高开 +2%~+5%（忌低开走弱）",
            "早盘快速消化抛压并站稳均线可看连板承接；若高潮次日则等回踩低吸",
            "竞价低开且开盘 10 分钟跌破昨日收盘价，果断放弃",
        )

    return (
        "观察次日集合竞价是否站稳昨收上方及板块前排反馈",
        "等待分时放量突破均价线且板块共振走强再考虑试错",
        "若早盘水下弱势震荡、均线压制，保持观望",
    )


def analyze_stock_intraday(
    ctx: IntradayContext,
    *,
    code: str,
    pct_chg: float,
    status: str = "涨停",
    role: str = "",
    theme_stage: str = "观察期",
    lb_days: int = 0,
    turnover_pct: float = 0.0,
    open_times: int = 0,
    first_seal_time: str = "",
) -> IntradayProfile:
    """提取单只股票当日 1 分钟分时全维度特征并生成次日交易策略预案。"""
    sym = to_prefixed_symbol(code)
    df = ctx.get_stock_df(sym)
    if df.empty or len(df) < 10:
        return IntradayProfile(
            symbol=sym, code=code, trade_date=ctx.trade_date, has_data=False
        )

    is_20cm = is_elastic_board(code)
    is_limit_up = status == "涨停"
    is_limit_down = status == "跌停"

    close_last = float(df["close"].iloc[-1])
    # 由收盘价与当日精确涨跌幅反推昨收价（最准确，自动兼容除权/不同涨跌幅板）
    prev_close = close_last / (1.0 + pct_chg / 100.0) if abs(1.0 + pct_chg / 100.0) > 1e-6 else float(df["open"].iloc[0])

    open_p = float(df["open"].iloc[0])
    high_p = float(df["high"].max())
    low_p = float(df["low"].min())

    open_pct = round((open_p / prev_close - 1.0) * 100.0, 2)
    high_pct = round((high_p / prev_close - 1.0) * 100.0, 2)
    low_pct = round((low_p / prev_close - 1.0) * 100.0, 2)
    close_pct = round((close_last / prev_close - 1.0) * 100.0, 2)
    amplitude_pct = round((high_p - low_p) / prev_close * 100.0, 2)

    # 成交额分布：全天、前 3 分钟（仅 1m 分时精确可用）、上午、尾盘 30 分钟
    bar_mins = _infer_bar_minutes(df)
    amt = df["amount"].fillna(0.0).astype(float)
    vol = df["volume"].fillna(0.0).astype(float)
    total_amt = float(amt.sum())

    hhmm = df["datetime"].dt.strftime("%H%M")
    if bar_mins <= 3:
        m3_mask = hhmm <= "0933"
        open_3m_amt = float(amt[m3_mask].sum()) if m3_mask.any() else float(amt.iloc[:3].sum())
        open_3m_yi: float | None = round(open_3m_amt / 1e8, 2)
        open_3m_ratio: float | None = round(open_3m_amt / total_amt * 100.0, 1) if total_amt > 0 else 0.0
    else:
        open_3m_yi = None
        open_3m_ratio = None

    am_mask = hhmm <= "1130"
    tail_mask = hhmm >= "1430"
    am_ratio = round(float(amt[am_mask].sum()) / total_amt * 100.0, 1) if total_amt > 0 else 0.0
    tail_ratio = round(float(amt[tail_mask].sum()) / total_amt * 100.0, 1) if total_amt > 0 else 0.0

    tail_df = df[tail_mask]
    if len(tail_df) >= 2 and float(tail_df["open"].iloc[0]) > 0:
        tail_chg = round((float(tail_df["close"].iloc[-1]) / float(tail_df["open"].iloc[0]) - 1.0) * 100.0, 2)
    else:
        tail_chg = 0.0

    # 分时均价线 (VWAP) 与承接占比
    cum_amt = amt.cumsum()
    cum_vol = vol.cumsum()
    with np.errstate(divide="ignore", invalid="ignore"):
        vwap = np.where(cum_vol > 0, cum_amt / cum_vol, df["close"].values)
    # 兼容部分接口 volume 单位是手（100股）导致 amount/volume 差 100 倍的情况
    median_ratio = float(np.nanmedian(vwap / np.where(df["close"].values > 0, df["close"].values, 1.0)))
    if 50.0 < median_ratio < 150.0:
        vwap = vwap / 100.0
    above_vwap_ratio = round(float((df["close"].values >= vwap - 1e-4).mean()) * 100.0, 1)
    if is_limit_down and amplitude_pct <= 0.05:
        above_vwap_ratio = 0.0
    close_vs_vwap = round((close_last / float(vwap[-1]) - 1.0) * 100.0, 2) if vwap[-1] > 0 else 0.0

    # 涨停封板节奏与回撤硬度（仅针对涨停或日内曾冲高触板标的，避免一字跌停出现虚假“触板回撤+0.0%”）
    can_track_touch = is_limit_up or (
        not is_limit_down and close_pct > -4.0 and high_pct >= (15.0 if is_20cm else 8.0)
    )
    limit_tol = close_last * 0.9985 if is_limit_up else high_p * 0.9985
    touch_mask = (df["high"] >= limit_tol) if can_track_touch else pd.Series(False, index=df.index)
    sealed_mask = (df["close"] >= limit_tol) if is_limit_up else pd.Series(False, index=df.index)
    sealed_minutes = int(sealed_mask.sum()) * bar_mins if is_limit_up else 0

    if touch_mask.any():
        first_touch_idx = int(touch_mask.idxmax())
        first_touch_dt = df["datetime"].iloc[first_touch_idx]
        first_touch_str = first_touch_dt.strftime("%H:%M")
        # 启动点：取触板之前的最低点时间
        before_df = df.iloc[: first_touch_idx + 1]
        low_before_idx = int(before_df["low"].idxmin())
        pullup_start_dt = df["datetime"].iloc[low_before_idx]
        pullup_minutes = max(bar_mins, (first_touch_idx - low_before_idx + 1) * bar_mins)

        # 触板后的最大回撤幅度（越接近 0 说明封板越硬/开板承接越强）
        after_df = df.iloc[first_touch_idx:]
        min_after = float(after_df["low"].min())
        max_retrace = round((min_after / high_p - 1.0) * 100.0, 2) if high_p > 0 else 0.0
    else:
        first_touch_dt = df["datetime"].iloc[0] if is_limit_down else df["datetime"].iloc[-1]
        pullup_start_dt = df["datetime"].iloc[0]
        first_touch_str = "-"
        pullup_minutes = None
        max_retrace = None

    # 大盘分时共振 / 逆势破局度
    ref_idx_df = ctx.get_ref_index_df(code)
    resonance_tag, idx_move = _calc_index_resonance(
        ref_idx_df, pullup_start_dt, first_touch_dt, is_limit_up, close_pct
    )

    # 精准识别分时形态
    seal_digits = re.sub(r"\D", "", first_seal_time or "")
    seal_hhmm = seal_digits[:4] if len(seal_digits) >= 4 else first_touch_str.replace(":", "")
    if is_limit_down or close_pct <= -5.0:
        pattern = "水下破位/核按钮"
    elif is_limit_up:
        if amplitude_pct <= 0.3 and open_pct >= (19.0 if is_20cm else 9.5):
            pattern = "缩量一字"
        elif open_pct >= (19.0 if is_20cm else 9.5) and amplitude_pct > 0.3:
            pattern = "T字换手回封"
        elif low_pct <= -3.0:
            pattern = "深水大长腿/反核"
        elif open_pct >= (8.0 if is_20cm else 5.0) and seal_hhmm <= "0935":
            pattern = "高开秒板抢筹"
        elif seal_hhmm <= "0945":
            pattern = "早盘急拉先锋"
        elif seal_hhmm >= "1430":
            pattern = "尾盘偷袭板"
        elif seal_hhmm >= "1300":
            pattern = "午后强攻板"
        elif open_times >= 1 or (max_retrace is not None and max_retrace <= -2.0):
            pattern = "盘中分歧回封"
        else:
            pattern = "换手洗盘上板"
    else:
        # 非涨停核心股（趋势中军 / 昨涨停续强 / 炸板）
        if high_pct - close_pct >= 5.0:
            pattern = "冲高回落/炸板承压"
        elif above_vwap_ratio >= 65.0 and close_pct >= -1.5:
            pattern = "均线强承接(中军)"
        elif close_pct < -2.0 and above_vwap_ratio < 35.0:
            pattern = "水下破位/核按钮"
        else:
            pattern = "分歧震荡换手"

    # 综合分时质量分（0~100）
    score = 55.0
    if is_limit_up:
        pattern_bonus = {
            "早盘急拉先锋": 22.0,
            "深水大长腿/反核": 22.0,
            "换手洗盘上板": 18.0,
            "T字换手回封": 18.0,
            "高开秒板抢筹": 16.0,
            "盘中分歧回封": 12.0,
            "午后强攻板": 10.0,
            "缩量一字": 6.0,    # 缩量一字强但缺换手，次日持币接力性价比偏低，故给中性偏强分
            "尾盘偷袭板": -8.0,
        }.get(pattern, 8.0)
        score += pattern_bonus
        if max_retrace is not None:
            if max_retrace >= -0.5:
                score += 6.0
            elif max_retrace <= -4.0:
                score -= 8.0
        if resonance_tag == "逆势破局拉升":
            score += 10.0
        elif resonance_tag == "大盘共振拉升":
            score += 6.0
        if above_vwap_ratio >= 80.0:
            score += 5.0
    elif is_limit_down or close_pct <= -5.0:
        score = max(5.0, 25.0 + close_pct * 2.0)
    else:
        # 趋势中军 / 非涨停核心评分
        score = 45.0 + (above_vwap_ratio - 50.0) * 0.45 + close_pct * 2.0
        if resonance_tag in ("逆势破局拉升", "逆势抗跌承接"):
            score += 10.0
        if pattern == "冲高回落/炸板承压":
            score -= 15.0

    intraday_score = round(_clamp(score), 1)

    bid_anchor, entry_rule, abort_rule = _build_next_day_plan(
        pattern=pattern,
        role=role,
        theme_stage=theme_stage,
        status=status,
        lb_days=lb_days,
        pct_chg=pct_chg,
        turnover_pct=turnover_pct,
        above_vwap=above_vwap_ratio,
        max_retrace=max_retrace,
        resonance_tag=resonance_tag,
        is_20cm=is_20cm,
    )

    return IntradayProfile(
        symbol=sym,
        code=code,
        trade_date=ctx.trade_date,
        has_data=True,
        bars_count=len(df),
        open_pct=open_pct,
        high_pct=high_pct,
        low_pct=low_pct,
        close_pct=close_pct,
        amplitude_pct=amplitude_pct,
        open_3m_amount_yi=open_3m_yi,
        open_3m_ratio_pct=open_3m_ratio,
        above_vwap_ratio_pct=above_vwap_ratio,
        close_vs_vwap_pct=close_vs_vwap,
        first_touch_time=first_touch_str,
        pullup_minutes=pullup_minutes,
        sealed_minutes=sealed_minutes,
        max_retrace_after_touch_pct=max_retrace,
        am_amount_ratio_pct=am_ratio,
        tail_30m_amount_ratio_pct=tail_ratio,
        tail_30m_chg_pct=tail_chg,
        index_resonance_tag=resonance_tag,
        index_move_during_pullup_pct=idx_move,
        pattern=pattern,
        intraday_score=intraday_score,
        next_day_bid_anchor=bid_anchor,
        next_day_entry_rule=entry_rule,
        next_day_abort_rule=abort_rule,
    )


def build_intraday_sparkline(
    ctx: IntradayContext,
    *,
    code: str,
    pct_chg: float,
    step: int = 3,
) -> list[list[Any]]:
    """采样当日 1 分钟价格与 VWAP 均线相对昨收涨跌幅点位 [[price_pct, vwap_pct, hhmm, vol_norm], ...]。"""
    if not ctx.available:
        return []
    df = ctx.get_stock_df(code)
    if df.empty or len(df) < 5:
        return []

    close_last = float(df["close"].iloc[-1])
    prev_close = (
        close_last / (1.0 + pct_chg / 100.0)
        if abs(1.0 + pct_chg / 100.0) > 1e-6
        else float(df["open"].iloc[0])
    )
    if prev_close <= 0:
        return []

    amt = df["amount"].fillna(0.0).astype(float)
    vol = df["volume"].fillna(0.0).astype(float)
    cum_amt = amt.cumsum()
    cum_vol = vol.cumsum()
    with np.errstate(divide="ignore", invalid="ignore"):
        vwap = np.where(cum_vol > 0, cum_amt / cum_vol, df["close"].values)
    median_ratio = float(
        np.nanmedian(vwap / np.where(df["close"].values > 0, df["close"].values, 1.0))
    )
    if 50.0 < median_ratio < 150.0:
        vwap = vwap / 100.0

    closes = df["close"].astype(float).values
    vols = vol.values
    step_n = 1 if _infer_bar_minutes(df) >= 4 else max(1, step)
    idxs = list(range(0, len(df), step_n))
    if idxs[-1] != len(df) - 1:
        idxs.append(len(df) - 1)

    bucket_vols: list[float] = []
    prev_i = -1
    for i in idxs:
        bv = float(vols[prev_i + 1 : i + 1].sum()) if i > prev_i else float(vols[i])
        bucket_vols.append(max(0.0, bv))
        prev_i = i
    max_bv = max(bucket_vols) if bucket_vols else 0.0

    pts: list[list[Any]] = []
    for k, i in enumerate(idxs):
        p_pct = round((float(closes[i]) / prev_close - 1.0) * 100.0, 2)
        v_pct = round((float(vwap[i]) / prev_close - 1.0) * 100.0, 2) if vwap[i] > 0 else p_pct
        hhmm = df["datetime"].iloc[i].strftime("%H:%M")
        vol_norm = int(round((bucket_vols[k] / max_bv) * 100)) if max_bv > 0 else 0
        pts.append([p_pct, v_pct, hhmm, vol_norm])
    return pts


def build_index_sparklines(
    ctx: IntradayContext,
    *,
    sh_pct_chg: float,
    sz_pct_chg: float | None = None,
    cyb_pct_chg: float,
    csi1000_pct_chg: float | None = None,
    small_cap_pct_chg: float | None = None,
    micro_pct_chg: float | None = None,
    prev_closes: dict[str, float | None] | None = None,
    step: int = 3,
) -> dict[str, dict[str, float]]:
    """生成上证、深证成指、创业板指、中证1000、国证2000与微盘股 3 分钟采样分时涨跌幅字典 {symbol: {hhmm: pct}}。"""
    out: dict[str, dict[str, float]] = {}
    if not ctx.indices:
        return out
    pairs: list[tuple[str, float | None]] = [
        ("sh000001", sh_pct_chg),
        ("sz399001", sz_pct_chg),
        ("sz399006", cyb_pct_chg),
        ("sh000852", csi1000_pct_chg),
        ("sz399303", small_cap_pct_chg),
        ("ths883418", micro_pct_chg),
    ]
    prev_map = prev_closes or {}
    for sym, daily_pct in pairs:
        idf = ctx.indices.get(sym)
        if idf is None or idf.empty or len(idf) < 5:
            continue
        last_c = float(idf["close"].iloc[-1])
        hint_prev = prev_map.get(sym)
        if daily_pct is not None and abs(1.0 + daily_pct / 100.0) > 1e-6:
            prev_c = last_c / (1.0 + daily_pct / 100.0)
        elif hint_prev is not None and hint_prev > 0:
            prev_c = float(hint_prev)
        else:
            prev_c = float(idf["open"].iloc[0])
        if prev_c <= 0:
            continue
        step_n = 1 if _infer_bar_minutes(idf) >= 4 else max(1, step)
        idxs = list(range(0, len(idf), step_n))
        if idxs[-1] != len(idf) - 1:
            idxs.append(len(idf) - 1)
        series_map: dict[str, float] = {}
        for i in idxs:
            hhmm = idf["datetime"].iloc[i].strftime("%H:%M")
            series_map[hhmm] = round((float(idf["close"].iloc[i]) / prev_c - 1.0) * 100.0, 2)
        out[sym] = series_map
    return out

