"""个股精细分类与概念元数据抓取及缓存管理（F10 申万行业 + 东财共识热词 + 同花顺概念体量）。"""

from __future__ import annotations

import datetime as dt
import logging
import time
from typing import Any

import akshare as ak
import pandas as pd
import requests

from ..paths import CONCEPT_META_PATH, STOCK_TAXONOMY_PATH
from .taxonomy_rules import (
    BROAD_CONCEPTS,
    _parse_hot_concepts_list,
    canonical_concept_name,
    is_valid_concept,
)
from .utils import (
    call_with_retry,
    load_collector_config,
    normalize_code,
    save_dataframe,
    to_numeric_safe,
    to_prefixed_symbol,
)

TAXONOMY_CACHE_PATH = STOCK_TAXONOMY_PATH
THS_CONCEPT_META_PATH = CONCEPT_META_PATH


def _should_export_csv() -> bool:
    cfg = load_collector_config()
    return bool((cfg.get("collector") or {}).get("export_csv", False))


def fetch_ths_concept_flow_and_meta(
    *,
    max_retries: int = 3,
    backoff_sec: float = 2.0,
    logger: logging.Logger | None = None,
) -> pd.DataFrame:
    """拉取同花顺全量细分概念即时资金流与涨跌幅，并更新概念成分家数字典。"""
    df = call_with_retry(
        lambda: ak.stock_fund_flow_concept_ths(symbol="即时"),
        max_retries=max_retries,
        backoff_sec=backoff_sec,
        logger=logger,
        label="stock_fund_flow_concept_ths",
    )
    if df is None or df.empty:
        return pd.DataFrame()

    out = df.copy()
    rename_map = {
        "行业": "concept_name",
        "行业指数": "concept_index",
        "行业-涨跌幅": "pct_chg",
        "流入资金": "inflow_yi",
        "流出资金": "outflow_yi",
        "净额": "net_inflow_yi",
        "公司家数": "constituent_count",
        "领涨股": "leader_stock",
        "领涨股-涨跌幅": "leader_pct_chg",
    }
    out = out.rename(columns={k: v for k, v in rename_map.items() if k in out.columns})
    for col in ("pct_chg", "inflow_yi", "outflow_yi", "net_inflow_yi", "constituent_count", "leader_pct_chg"):
        if col in out.columns:
            out[col] = to_numeric_safe(out[col])

    meta = out[["concept_name", "constituent_count"]].dropna().drop_duplicates(subset=["concept_name"])
    meta["constituent_count"] = meta["constituent_count"].astype(int)
    meta["updated_at"] = dt.date.today().strftime("%Y-%m-%d")
    save_dataframe(meta, THS_CONCEPT_META_PATH, export_csv=_should_export_csv())
    return out


def load_concept_meta_map() -> dict[str, int]:
    """读取本地概念成分股家数字典 {概念名: 公司家数}。"""
    if not THS_CONCEPT_META_PATH.exists():
        return {}
    df = pd.read_parquet(THS_CONCEPT_META_PATH)
    if df.empty:
        return {}
    return dict(zip(df["concept_name"].astype(str), df["constituent_count"].astype(int)))


def _fetch_hot_keywords_only(code6: str) -> tuple[str, str]:
    """仅拉取单票东财热门关键词与主热词（emappdata 接口，无 push2 限流）。"""
    sym = to_prefixed_symbol(code6).upper()
    hot_concepts: list[str] = []
    top_hot_concept = ""
    kw_df = ak.stock_hot_keyword_em(symbol=sym)
    if kw_df is not None and not kw_df.empty and "概念名称" in kw_df.columns:
        latest_t = kw_df["时间"].max()
        sub = kw_df[kw_df["时间"] == latest_t].copy()
        sub["热度_num"] = to_numeric_safe(sub["热度"]).fillna(0)
        sub = sub.sort_values("热度_num", ascending=False)
        for _, kr in sub.iterrows():
            cname = canonical_concept_name(str(kr["概念名称"]).strip())
            if not is_valid_concept(cname):
                continue
            hot_concepts.append(f"{cname}:{int(kr['热度_num'])}")
            if not top_hot_concept and cname not in BROAD_CONCEPTS:
                top_hot_concept = cname
        if not top_hot_concept and hot_concepts:
            top_hot_concept = hot_concepts[0].split(":")[0]
    return "|".join(hot_concepts[:8]), top_hot_concept


def _fetch_single_stock_taxonomy(
    code6: str,
    *,
    session: requests.Session,
    fetch_hot_kw: bool = True,
    timeout: int = 8,
) -> dict[str, Any]:
    """通过东财 F10 CoreConception（非 push2）+ 可选东财热词获取单股精细分类。"""
    sym = to_prefixed_symbol(code6).upper()
    url = f"https://emweb.securities.eastmoney.com/PC_HSF10/CoreConception/PageAjax?code={sym}"
    r = session.get(url, timeout=timeout)
    r.raise_for_status()
    data = r.json()
    ssbk = data.get("ssbk") or []

    ssbk_sorted = sorted(ssbk, key=lambda x: int(x.get("BOARD_RANK") or 999))
    sw1 = str(ssbk_sorted[0].get("BOARD_NAME", "")).strip() if len(ssbk_sorted) >= 1 else ""
    sw2 = str(ssbk_sorted[1].get("BOARD_NAME", "")).strip() if len(ssbk_sorted) >= 2 else ""
    sw3 = str(ssbk_sorted[2].get("BOARD_NAME", "")).strip() if len(ssbk_sorted) >= 3 else ""

    industry_set = {sw1, sw2, sw3}
    concepts: list[str] = []
    precise_concepts: list[str] = []

    for item in ssbk_sorted[3:]:
        bname = str(item.get("BOARD_NAME", "") or "").strip()
        if not bname or bname in industry_set or not is_valid_concept(bname):
            continue
        if bname not in concepts:
            concepts.append(bname)
        if str(item.get("IS_PRECISE", "")) == "1" and bname not in precise_concepts:
            precise_concepts.append(bname)

    hot_str = ""
    top_hot_concept = ""
    if fetch_hot_kw:
        try:
            hot_str, top_hot_concept = _fetch_hot_keywords_only(code6)
            for cname, _ in _parse_hot_concepts_list(hot_str):
                if cname not in concepts:
                    concepts.append(cname)
        except Exception:
            pass

    return {
        "code": normalize_code(code6),
        "symbol": to_prefixed_symbol(code6),
        "sw1": sw1,
        "sw2": sw2,
        "sw3": sw3,
        "concepts": "|".join(concepts),
        "precise_concepts": "|".join(precise_concepts),
        "hot_concepts": hot_str,
        "top_hot_concept": top_hot_concept,
        "updated_at": dt.date.today().strftime("%Y-%m-%d"),
    }


def refresh_hot_keywords_in_taxonomy(
    codes: list[str],
    *,
    only_missing: bool = False,
    request_interval_sec: float = 0.04,
    logger: logging.Logger | None = None,
) -> pd.DataFrame:
    """快速批量刷新指定股票列表的东财热门关键词热度（不重拉 F10）。"""
    norm_codes = sorted({normalize_code(c) for c in codes if normalize_code(c).isdigit() and len(normalize_code(c)) == 6})
    if not norm_codes or not TAXONOMY_CACHE_PATH.exists():
        return pd.DataFrame()

    cache_df = pd.read_parquet(TAXONOMY_CACHE_PATH)
    cache_df["code"] = cache_df["code"].map(normalize_code)
    today_str = dt.date.today().strftime("%Y-%m-%d")
    if "hot_updated_at" not in cache_df.columns:
        cache_df["hot_updated_at"] = ""

    existing_map = cache_df.set_index("code").to_dict("index")
    targets: list[str] = []
    for c in norm_codes:
        rec = existing_map.get(c)
        if not rec:
            continue
        has_hot = bool(str(rec.get("hot_concepts") or "").strip())
        hot_dt = str(rec.get("hot_updated_at") or "").strip()
        if only_missing:
            if not has_hot:
                targets.append(c)
        elif not has_hot or hot_dt != today_str:
            targets.append(c)

    if targets and logger:
        logger.info("刷新东财实时题材热词: %d 只标的...", len(targets))

    updated_cnt = 0
    for i, c in enumerate(targets, start=1):
        try:
            hot_str, top_str = _fetch_hot_keywords_only(c)
            if hot_str:
                mask = cache_df["code"] == c
                cache_df.loc[mask, "hot_concepts"] = hot_str
                cache_df.loc[mask, "top_hot_concept"] = top_str
                cache_df.loc[mask, "hot_updated_at"] = today_str
                old_cs = str(cache_df.loc[mask, "concepts"].iloc[0] or "")
                c_list = [x.strip() for x in old_cs.split("|") if x.strip()]
                for hc in _parse_hot_concepts_list(hot_str):
                    if hc[0] not in c_list:
                        c_list.append(hc[0])
                cache_df.loc[mask, "concepts"] = "|".join(c_list)
                updated_cnt += 1
        except Exception:
            pass
        if request_interval_sec > 0 and i < len(targets):
            time.sleep(request_interval_sec)

    if updated_cnt > 0:
        save_dataframe(cache_df, TAXONOMY_CACHE_PATH, export_csv=_should_export_csv())
        if logger:
            logger.info("东财题材热词刷新完成: 更新 %d/%d 只", updated_cnt, len(targets))
    return cache_df[cache_df["code"].isin(set(norm_codes))].reset_index(drop=True)


def ensure_stock_taxonomy(
    codes: list[str],
    *,
    fetch_hot_kw: bool = False,
    cache_ttl_days: int = 30,
    request_interval_sec: float = 0.08,
    logger: logging.Logger | None = None,
) -> pd.DataFrame:
    """批量补齐指定股票列表的精细分类（申万1/2/3级 + 概念列表），命中本地缓存直接复用。"""
    norm_codes = sorted({normalize_code(c) for c in codes if normalize_code(c).isdigit() and len(normalize_code(c)) == 6})
    if not norm_codes:
        return pd.DataFrame()

    cache_df = pd.DataFrame()
    valid_cached: set[str] = set()
    today = dt.date.today()

    if TAXONOMY_CACHE_PATH.exists():
        cache_df = pd.read_parquet(TAXONOMY_CACHE_PATH)
        if not cache_df.empty and "code" in cache_df.columns:
            cache_df["code"] = cache_df["code"].map(normalize_code)
            if "updated_at" in cache_df.columns:
                upd = pd.to_datetime(cache_df["updated_at"], errors="coerce").dt.date
                fresh_mask = upd.notna() & ((today - upd).apply(lambda x: x.days) < cache_ttl_days)
                if fetch_hot_kw and "hot_concepts" in cache_df.columns:
                    fresh_mask = fresh_mask & (cache_df["hot_concepts"].fillna("") != "")
                valid_cached = set(cache_df.loc[fresh_mask, "code"].tolist())
            else:
                valid_cached = set(cache_df["code"].tolist())

    missing = [c for c in norm_codes if c not in valid_cached]
    if missing:
        if logger:
            logger.info(
                "精细题材分类缓存命中 %d/%d，需增量查询 %d 只股票（F10 申万三级+概念）...",
                len(norm_codes) - len(missing),
                len(norm_codes),
                len(missing),
            )
        session = requests.Session()
        session.headers.update(
            {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
                )
            }
        )
        new_rows: list[dict[str, Any]] = []
        failed = 0
        for i, code6 in enumerate(missing, start=1):
            try:
                rec = _fetch_single_stock_taxonomy(
                    code6, session=session, fetch_hot_kw=fetch_hot_kw
                )
                new_rows.append(rec)
            except Exception as exc:
                failed += 1
                if logger and failed <= 5:
                    logger.warning("查询 %s 精细分类失败: %s", code6, exc)
            if request_interval_sec > 0 and i < len(missing):
                time.sleep(request_interval_sec)
            if logger and (i % 50 == 0 or i == len(missing)):
                logger.info("精细分类增量进度: %d/%d | 成功=%d 失败=%d", i, len(missing), len(new_rows), failed)

        if new_rows:
            new_df = pd.DataFrame(new_rows)
            if not cache_df.empty:
                cache_df = cache_df[~cache_df["code"].isin(set(new_df["code"]))]
                cache_df = pd.concat([cache_df, new_df], ignore_index=True)
            else:
                cache_df = new_df
            cache_df = cache_df.sort_values("code").reset_index(drop=True)
            save_dataframe(cache_df, TAXONOMY_CACHE_PATH, export_csv=_should_export_csv())

    if cache_df.empty:
        return pd.DataFrame()
    if fetch_hot_kw:
        refresh_hot_keywords_in_taxonomy(
            norm_codes,
            only_missing=False,
            request_interval_sec=min(request_interval_sec, 0.05),
            logger=logger,
        )
        cache_df = pd.read_parquet(TAXONOMY_CACHE_PATH)
        cache_df["code"] = cache_df["code"].map(normalize_code)
    return cache_df[cache_df["code"].isin(set(norm_codes))].reset_index(drop=True)


def enrich_pool_with_taxonomy(
    df: pd.DataFrame, tax_df: pd.DataFrame
) -> pd.DataFrame:
    """将申万三级行业与精细概念/热词列合并到涨停/炸板/跌停/昨涨停表中。"""
    if df.empty or tax_df.empty or "code" not in df.columns:
        return df
    drop_cols = [c for c in ("sw1", "sw2", "sw3", "concepts", "precise_concepts", "hot_concepts", "top_hot_concept") if c in df.columns]
    base = df.drop(columns=drop_cols) if drop_cols else df.copy()
    cols = ["code", "sw1", "sw2", "sw3", "concepts", "precise_concepts", "hot_concepts", "top_hot_concept"]
    use_cols = [c for c in cols if c in tax_df.columns]
    return base.merge(tax_df[use_cols].drop_duplicates(subset=["code"]), on="code", how="left")


_SNAPSHOT_COLS = [
    "code", "sw1", "sw2", "sw3", "concepts", "precise_concepts", "hot_concepts", "top_hot_concept",
]


def extract_snapshot_from_pools(
    dfs: list[pd.DataFrame],
    snapshot_date: str,
) -> pd.DataFrame:
    """从已落盘的涨停/昨涨停/炸板/跌停池中提取当日冻结的个股热词快照（用于历史回放防前视偏差）。"""
    chunks: list[pd.DataFrame] = []
    for df in dfs:
        if df is None or df.empty or "code" not in df.columns:
            continue
        use_cols = [c for c in _SNAPSHOT_COLS if c in df.columns]
        if "hot_concepts" not in use_cols:
            continue
        sub = df[use_cols].copy()
        sub["code"] = sub["code"].map(normalize_code)
        chunks.append(sub)
    if not chunks:
        return pd.DataFrame()
    merged = pd.concat(chunks, ignore_index=True)
    for col in _SNAPSHOT_COLS:
        if col not in merged.columns:
            merged[col] = ""
    merged["_has_hot"] = merged["hot_concepts"].fillna("").astype(str).str.strip() != ""
    merged = (
        merged.sort_values(["code", "_has_hot"], ascending=[True, False])
        .drop_duplicates(subset=["code"])
        .drop(columns=["_has_hot"])
        .reset_index(drop=True)
    )
    merged["snapshot_date"] = snapshot_date
    return merged


def save_stock_hot_snapshot(
    snapshot_path,
    tax_df: pd.DataFrame,
    snapshot_date: str,
) -> None:
    """保存当日上榜股的东财热词与精细分类快照到 data/daily/themes/YYYY-MM-DD/stock_hot_snapshot.parquet。"""
    if tax_df is None or tax_df.empty or "code" not in tax_df.columns:
        return
    cols = [c for c in _SNAPSHOT_COLS if c in tax_df.columns]
    snap = tax_df[cols].drop_duplicates(subset=["code"]).copy()
    for col in _SNAPSHOT_COLS:
        if col not in snap.columns:
            snap[col] = ""
    snap["snapshot_date"] = snapshot_date
    save_dataframe(snap, snapshot_path, export_csv=_should_export_csv())


def load_stock_hot_snapshot(snapshot_path) -> pd.DataFrame:
    """读取指定交易日冻结的个股热词快照。"""
    if snapshot_path is None or not snapshot_path.exists():
        return pd.DataFrame()
    df = pd.read_parquet(snapshot_path)
    if not df.empty and "code" in df.columns:
        df["code"] = df["code"].map(normalize_code)
    return df
