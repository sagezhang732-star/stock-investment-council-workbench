from __future__ import annotations

import json
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

import akshare as ak
import numpy as np
import pandas as pd
import requests

from .config import CACHE_DIR, PRICE_DIR
from .storage import read_cached_csv, save_cached_csv


USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0 Safari/537.36"
)
EASTMONEY_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"
TENCENT_QUOTE_URL = "https://qt.gtimg.cn/q="


class DataSourceError(RuntimeError):
    pass


class RequestClient:
    def __init__(self, timeout: int = 25) -> None:
        self.timeout = timeout
        self.local = threading.local()

    @property
    def session(self) -> requests.Session:
        session = getattr(self.local, "session", None)
        if session is None:
            session = requests.Session()
            session.headers.update(
                {
                    "User-Agent": USER_AGENT,
                    "Accept": "application/json,text/plain,*/*",
                    "Referer": "https://data.eastmoney.com/",
                }
            )
            self.local.session = session
        return session

    def get_json(self, url: str, params: dict[str, Any], retries: int = 3) -> dict[str, Any]:
        last_error: Exception | None = None
        for attempt in range(retries):
            try:
                response = self.session.get(url, params=params, timeout=self.timeout)
                response.raise_for_status()
                return response.json()
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                time.sleep(0.8 * (attempt + 1))
        raise DataSourceError(f"{url} 请求失败: {last_error}")


CLIENT = RequestClient()


def _cache_path(report_name: str, cache_key: str) -> Path:
    safe_key = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in cache_key)
    return CACHE_DIR / "eastmoney" / f"{report_name}_{safe_key}.csv"


def fetch_datacenter_report(
    report_name: str,
    filter_text: str,
    cache_key: str,
    *,
    sort_columns: str = "",
    sort_types: str = "",
    force: bool = False,
    progress: Callable[[int], None] | None = None,
) -> pd.DataFrame:
    cache = _cache_path(report_name, cache_key)
    if not force:
        cached = read_cached_csv(cache)
        if cached is not None and not cached.empty:
            return cached

    base_params: dict[str, Any] = {
        "pageSize": "5000",
        "pageNumber": "1",
        "reportName": report_name,
        "columns": "ALL",
        "source": "WEB",
        "client": "WEB",
        "filter": filter_text,
    }
    if sort_columns:
        base_params["sortColumns"] = sort_columns
        base_params["sortTypes"] = sort_types or "-1"

    first = CLIENT.get_json(EASTMONEY_URL, base_params)
    result = first.get("result")
    if not result:
        empty = pd.DataFrame()
        save_cached_csv(cache, empty)
        return empty

    pages = int(result.get("pages") or 1)
    rows = list(result.get("data") or [])
    if progress:
        progress(1)

    def fetch_page(page: int) -> tuple[int, list[dict[str, Any]]]:
        params = dict(base_params)
        params["pageNumber"] = str(page)
        payload = CLIENT.get_json(EASTMONEY_URL, params)
        page_result = payload.get("result") or {}
        return page, list(page_result.get("data") or [])

    if pages > 1:
        collected: dict[int, list[dict[str, Any]]] = {}
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = [pool.submit(fetch_page, page) for page in range(2, pages + 1)]
            for future in as_completed(futures):
                page, page_rows = future.result()
                collected[page] = page_rows
                if progress:
                    progress(1 + len(collected))
        for page in range(2, pages + 1):
            rows.extend(collected.get(page, []))

    frame = pd.DataFrame(rows)
    if not frame.empty:
        for column in ("SECURITY_CODE", "SECUCODE", "REPORT_DATE", "TRADE_DATE"):
            if column in frame.columns:
                frame[column] = frame[column].astype("string")
        save_cached_csv(cache, frame)
    return frame


def fetch_trade_calendar(force: bool = False) -> pd.DatetimeIndex:
    cache = CACHE_DIR / "calendar.csv"
    if not force:
        cached = read_cached_csv(cache)
        if cached is not None and "trade_date" in cached.columns:
            values = pd.to_datetime(cached["trade_date"], errors="coerce").dropna()
            return pd.DatetimeIndex(values)
    frame = ak.tool_trade_date_hist_sina()
    frame["trade_date"] = pd.to_datetime(frame["trade_date"], errors="coerce").dt.strftime(
        "%Y-%m-%d"
    )
    frame = frame.dropna().drop_duplicates()
    save_cached_csv(cache, frame)
    return pd.DatetimeIndex(pd.to_datetime(frame["trade_date"]))


def completed_trade_date(now: datetime | None = None) -> str:
    now = now or datetime.now()
    calendar = fetch_trade_calendar()
    current = pd.Timestamp(now.date())
    if now.time() >= datetime.strptime("20:00", "%H:%M").time():
        eligible = calendar[calendar <= current]
    else:
        eligible = calendar[calendar < current]
    if eligible.empty:
        raise DataSourceError("交易日历中没有可用日期")
    return eligible[-1].strftime("%Y-%m-%d")


def is_trade_date(day: date | str | None = None) -> bool:
    if day is None:
        current = datetime.now(timezone(timedelta(hours=8))).date()
    elif isinstance(day, str):
        current = datetime.strptime(day, "%Y-%m-%d").date()
    else:
        current = day
    calendar = fetch_trade_calendar()
    return pd.Timestamp(current) in calendar


def fetch_valuation_snapshot(trade_date: str, force: bool = False) -> pd.DataFrame:
    return fetch_datacenter_report(
        "RPT_VALUEANALYSIS_DET",
        f"(TRADE_DATE='{trade_date}')",
        trade_date,
        sort_columns="SECURITY_CODE",
        sort_types="1",
        force=force,
    )


def fetch_performance(report_date: str, force: bool = False) -> pd.DataFrame:
    return fetch_datacenter_report(
        "RPT_LICO_FN_CPD",
        f"(REPORTDATE='{report_date}')",
        report_date,
        sort_columns="SECURITY_CODE",
        sort_types="1",
        force=force,
    )


def fetch_balance(report_date: str, force: bool = False) -> pd.DataFrame:
    report_filter = (
        '(SECURITY_TYPE_CODE in ("058001001","058001008"))'
        '(TRADE_MARKET_CODE!="069001017")'
        f"(REPORT_DATE='{report_date}')"
    )
    return fetch_datacenter_report(
        "RPT_DMSK_FN_BALANCE",
        report_filter,
        report_date,
        sort_columns="SECURITY_CODE",
        sort_types="1",
        force=force,
    )


def fetch_cashflow(report_date: str, force: bool = False) -> pd.DataFrame:
    report_filter = (
        '(SECURITY_TYPE_CODE in ("058001001","058001008"))'
        '(TRADE_MARKET_CODE!="069001017")'
        f"(REPORT_DATE='{report_date}')"
    )
    return fetch_datacenter_report(
        "RPT_DMSK_FN_CASHFLOW",
        report_filter,
        report_date,
        sort_columns="SECURITY_CODE",
        sort_types="1",
        force=force,
    )


def fetch_dividends(report_date: str, force: bool = False) -> pd.DataFrame:
    return fetch_datacenter_report(
        "RPT_SHAREBONUS_DET",
        f"(REPORT_DATE='{report_date}')",
        report_date,
        sort_columns="SECURITY_CODE",
        sort_types="1",
        force=force,
    )


def fetch_sina_financial_snapshot(
    code: str, year: int, force: bool = False
) -> dict[str, Any]:
    code = _normalize_code(code)
    cache = CACHE_DIR / "sina_financial" / f"{code}_{year}.json"
    if cache.exists() and not force:
        try:
            return json.loads(cache.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
    frame = ak.stock_financial_analysis_indicator(
        symbol=code,
        start_year=str(year),
    )
    if frame.empty:
        raise DataSourceError(f"新浪财务指标为空: {code}")
    dates = frame["日期"].astype(str)
    annual = frame[dates.str.startswith(f"{year}-") & dates.str.endswith("12-31")]
    row = annual.iloc[-1] if not annual.empty else frame.iloc[-1]

    def number(column: str) -> float | None:
        if column not in frame.columns:
            return None
        try:
            value = float(row[column])
        except (TypeError, ValueError):
            return None
        return value if math.isfinite(value) else None

    payload = {
        "source": "新浪财经财务指标",
        "code": code,
        "period": str(row.get("日期", "")),
        "roe": number("净资产收益率(%)"),
        "debt_ratio": number("资产负债率(%)"),
        "netmargin": number("销售净利率(%)"),
        "current_ratio": number("流动比率"),
        "ocf_to_profit": number("经营现金净流量与净利润的比率(%)"),
    }
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return payload


def month_end_trade_dates(start: str, end: str) -> list[str]:
    calendar = fetch_trade_calendar()
    start_ts = pd.Timestamp(start)
    end_ts = pd.Timestamp(end)
    values = calendar[(calendar >= start_ts) & (calendar <= end_ts)]
    if values.empty:
        return []
    grouped = pd.Series(values).groupby([values.year, values.month]).max()
    return [pd.Timestamp(value).strftime("%Y-%m-%d") for value in grouped.tolist()]


def fetch_monthly_valuations(
    start: str,
    end: str,
    progress: Callable[[int, int], None] | None = None,
) -> pd.DataFrame:
    dates = month_end_trade_dates(start, end)
    frames: list[pd.DataFrame] = []
    total = len(dates)
    with ThreadPoolExecutor(max_workers=4) as pool:
        future_map = {
            pool.submit(fetch_valuation_snapshot, item): item for item in dates
        }
        completed = 0
        for future in as_completed(future_map):
            item = future_map[future]
            try:
                frame = future.result()
            except Exception:  # noqa: BLE001
                continue
            if not frame.empty:
                frame = frame.copy()
                frame["snapshot_date"] = item
                frames.append(frame)
            completed += 1
            if progress:
                progress(completed, total)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def _normalize_code(code: str) -> str:
    return str(code).zfill(6)


def ticker_with_market(code: str) -> str:
    code = _normalize_code(code)
    return f"sh{code}" if code.startswith("6") else f"sz{code}"


def _parse_tencent_quote(line: str) -> dict[str, Any] | None:
    if '="' not in line:
        return None
    payload = line.split('="', 1)[1].rsplit('"', 1)[0]
    parts = payload.split("~")
    if len(parts) < 53:
        return None
    try:
        code = _normalize_code(parts[2])
        return {
            "code": code,
            "name": parts[1],
            "price": float(parts[3] or 0),
            "prev_close": float(parts[4] or 0),
            "open": float(parts[5] or 0),
            "volume": float(parts[6] or 0),
            "timestamp": parts[30],
            "change": float(parts[31] or 0),
            "pct_change": float(parts[32] or 0),
            "high": float(parts[33] or 0),
            "low": float(parts[34] or 0),
            "amount_10k": float(parts[37] or 0),
            "turnover": float(parts[38] or 0),
            "pe_dynamic": float(parts[39] or 0),
            "amplitude": float(parts[43] or 0),
            "circ_mv_yi": float(parts[44] or 0),
            "total_mv_yi": float(parts[45] or 0),
            "pb": float(parts[46] or 0),
            "limit_up": float(parts[47] or 0),
            "limit_down": float(parts[48] or 0),
            "volume_ratio": float(parts[49] or 0),
            "pe_ttm_quote": float(parts[52] or 0),
        }
    except (ValueError, IndexError):
        return None


def _fetch_quote_batch(codes: list[str]) -> list[dict[str, Any]]:
    tickers = ",".join(ticker_with_market(code) for code in codes)
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            response = CLIENT.session.get(
                f"{TENCENT_QUOTE_URL}{tickers}",
                timeout=CLIENT.timeout,
                headers={"Referer": "https://gu.qq.com/"},
            )
            response.raise_for_status()
            response.encoding = "gbk"
            return [
                parsed
                for line in response.text.split(";")
                if (parsed := _parse_tencent_quote(line)) is not None
            ]
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            time.sleep(0.7 * (attempt + 1))
    raise DataSourceError(f"腾讯行情批次失败: {last_error}")


def fetch_realtime_quotes(codes: Iterable[str]) -> pd.DataFrame:
    code_list = [_normalize_code(code) for code in codes]
    batches = [code_list[i : i + 60] for i in range(0, len(code_list), 60)]
    rows: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(_fetch_quote_batch, batch) for batch in batches]
        for future in as_completed(futures):
            rows.extend(future.result())
    return pd.DataFrame(rows)


def fetch_price_history(
    code: str,
    start: str,
    end: str,
    force: bool = False,
) -> pd.DataFrame:
    code = _normalize_code(code)
    cache = PRICE_DIR / f"{ticker_with_market(code)}.csv"
    cached = None if force else read_cached_csv(cache)
    if cached is not None and not cached.empty and "date" in cached.columns:
        cached_dates = pd.to_datetime(cached["date"], errors="coerce")
        if (
            cached_dates.notna().any()
            and cached_dates.max() >= pd.Timestamp(end)
            and cached_dates.min() <= pd.Timestamp(start)
        ):
            selected = cached[
                (cached_dates >= pd.Timestamp(start)) & (cached_dates <= pd.Timestamp(end))
            ]
            return selected.reset_index(drop=True)
    # 不直接调用 ak.stock_zh_a_hist_tx：其内部先用 requests.get 请求起始年份，
    # 没有超时参数，线程池里偶发永久卡住。这里逐窗口直连同一腾讯接口，并为每次
    # 请求显式设置超时与有限重试。
    symbol = ticker_with_market(code)
    url = "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get"
    rows: list[list[Any]] = []
    for year in range(pd.Timestamp(start).year, pd.Timestamp(end).year + 1):
        params = {
            "_var": f"kline_dayqfq{year}",
            "param": f"{symbol},day,{year}-01-01,{year + 1}-12-31,640,qfq",
            "r": str(time.time()),
        }
        response = CLIENT.session.get(
            url,
            params=params,
            timeout=20,
            headers={"Referer": "https://gu.qq.com/"},
        )
        response.raise_for_status()
        text = response.text
        payload = json.loads(text[text.find("{") : text.rfind("}") + 1])
        data = (payload.get("data") or {}).get(symbol) or {}
        values = data.get("qfqday") or data.get("day") or []
        rows.extend([list(item[:6]) for item in values if len(item) >= 6])
    frame = (
        pd.DataFrame(rows, columns=["date", "open", "close", "high", "low", "amount"])
        if rows
        else pd.DataFrame(
            columns=["date", "open", "close", "high", "low", "amount"]
        )
    )
    if frame.empty:
        return frame
    frame = frame.copy()
    frame["date"] = pd.to_datetime(frame["date"], errors="coerce").dt.strftime(
        "%Y-%m-%d"
    )
    frame = frame.dropna(subset=["date"]).drop_duplicates("date", keep="last")
    frame = frame[
        (frame["date"] >= start) & (frame["date"] <= end)
    ].sort_values("date").reset_index(drop=True)
    for column in ("open", "close", "high", "low", "amount"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    save_cached_csv(cache, frame)
    return frame


def fetch_index_history(start: str, end: str, force: bool = False) -> pd.DataFrame:
    cache = CACHE_DIR / "csi300.csv"
    if not force:
        cached = read_cached_csv(cache)
        if cached is not None and not cached.empty and "date" in cached.columns:
            dates = pd.to_datetime(cached["date"], errors="coerce")
            selected = cached[
                (dates >= pd.Timestamp(start)) & (dates <= pd.Timestamp(end))
            ]
            if (
                not selected.empty
                and dates.min() <= pd.Timestamp(start)
                and dates.max() >= pd.Timestamp(end)
            ):
                return selected.reset_index(drop=True)
    url = "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get"
    rows: list[list[Any]] = []
    start_year = pd.Timestamp(start).year
    end_year = pd.Timestamp(end).year
    for year in range(start_year, end_year + 1):
        params = {
            "_var": f"kline_dayqfq{year}",
            "param": f"sh000300,day,{year}-01-01,{year + 1}-12-31,640,qfq",
            "r": str(time.time()),
        }
        response = CLIENT.session.get(
            url, params=params, timeout=20, headers={"Referer": "https://gu.qq.com/"}
        )
        response.raise_for_status()
        text = response.text
        payload = json.loads(text[text.find("{") : text.rfind("}") + 1])
        data = (payload.get("data") or {}).get("sh000300") or {}
        values = data.get("qfqday") or data.get("day") or []
        rows.extend([list(item[:6]) for item in values if len(item) >= 6])
    if not rows:
        raise DataSourceError("沪深300历史行情为空")
    frame = pd.DataFrame(rows, columns=["date", "open", "close", "high", "low", "amount"])
    frame["date"] = pd.to_datetime(frame["date"], errors="coerce").dt.strftime("%Y-%m-%d")
    for column in ("open", "close", "high", "low", "amount"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame = frame.drop_duplicates("date").sort_values("date")
    frame = frame[
        (pd.to_datetime(frame["date"]) >= pd.Timestamp(start))
        & (pd.to_datetime(frame["date"]) <= pd.Timestamp(end))
    ].reset_index(drop=True)
    save_cached_csv(cache, frame)
    return frame


def market_cap_band(value: float) -> str:
    if not math.isfinite(value) or value <= 0:
        return "未知"
    if value < 50e8:
        return "<50亿"
    if value < 100e8:
        return "50-100亿"
    if value < 300e8:
        return "100-300亿"
    if value < 1000e8:
        return "300-1000亿"
    return ">1000亿"


def robust_number(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return np.nan
    return number if math.isfinite(number) else np.nan
