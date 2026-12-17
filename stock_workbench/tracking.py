from __future__ import annotations

import calendar
import json
import math
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

import numpy as np
import pandas as pd

from .config import DATA_DIR, EXPERT_BY_ID, EXPERT_SPECS, EXPORT_DIR
from .providers import (
    fetch_index_history,
    fetch_price_history,
    fetch_trade_calendar,
)
from .storage import dump_json, save_csv


TRACKING_DIR = DATA_DIR / "tracking"
TRACKING_DB_PATH = TRACKING_DIR / "tracking.sqlite3"
TRACKING_LATEST_PATH = EXPORT_DIR / "tracking_latest.json"
TRACKING_PERFORMANCE_LATEST_PATH = EXPORT_DIR / "tracking_performance_latest.json"
TRACKING_DETAIL_DIR = EXPORT_DIR / "tracking_details"
TRACKING_PRICE_DIR = EXPORT_DIR / "tracking_prices"

INITIAL_CAPITAL = 1_000_000.0
ONE_WAY_FEE_RATE = 0.002
TRACKING_START_HISTORY_YEARS = 5
FORWARD_MILESTONES = (5, 20, 60, 120, 250, 750, 1250)

HORIZONS: tuple[dict[str, Any], ...] = (
    {"key": "1w", "label": "1周", "days": 7, "months": 0},
    {"key": "1m", "label": "1个月", "days": None, "months": 1},
    {"key": "3m", "label": "3个月", "days": None, "months": 3},
    {"key": "6m", "label": "6个月", "days": None, "months": 6},
    {"key": "12m", "label": "12个月", "days": None, "months": 12},
    {"key": "24m", "label": "24个月", "days": None, "months": 24},
)
HORIZON_BY_KEY = {item["key"]: item for item in HORIZONS}

EXPERT_ORDER = [item.id for item in EXPERT_SPECS]
SHORT_NAME_TO_ID = {item.short_name: item.id for item in EXPERT_SPECS}


def _iso(value: date | datetime | str) -> str:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value)[:10]


def _date(value: date | datetime | str) -> date:
    return datetime.strptime(_iso(value), "%Y-%m-%d").date()


def _finite(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _add_months(day: date, months: int) -> date:
    total = day.year * 12 + (day.month - 1) + months
    year, month_index = divmod(total, 12)
    month = month_index + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(day.day, last_day))


def _subtract_years(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year - years)
    except ValueError:
        return day.replace(year=day.year - years, day=28)


def _normalise_history(frame: pd.DataFrame | None) -> pd.DataFrame:
    if frame is None or frame.empty or "date" not in frame.columns:
        return pd.DataFrame(columns=["date", "open", "close", "high", "low", "amount"])
    result = frame.copy()
    result["date"] = result["date"].map(_iso)
    for column in ("open", "close", "high", "low", "amount"):
        if column not in result.columns:
            result[column] = np.nan
        result[column] = pd.to_numeric(result[column], errors="coerce")
    result = result.dropna(subset=["date", "close"]).drop_duplicates("date", keep="last")
    return result.sort_values("date").reset_index(drop=True)


class MarketDataGateway:
    """网络数据适配层。测试时可整体替换，不依赖外部行情。"""

    def __init__(self) -> None:
        self._prices: dict[str, pd.DataFrame] = {}
        self._benchmark = pd.DataFrame()
        self._calendar: list[str] | None = None

    def calendar(self) -> list[str]:
        if self._calendar is None:
            values = fetch_trade_calendar()
            self._calendar = [_iso(item) for item in values]
        return self._calendar

    def prefetch(self, codes: Iterable[str], start: str, end: str) -> None:
        missing = [str(code).zfill(6) for code in set(codes) if str(code).zfill(6) not in self._prices]
        if missing:
            with ThreadPoolExecutor(max_workers=6) as pool:
                futures = {
                    pool.submit(fetch_price_history, code, start, end): code
                    for code in missing
                }
                for future in as_completed(futures):
                    code = futures[future]
                    try:
                        self._prices[code] = _normalise_history(future.result())
                    except Exception:  # noqa: BLE001
                        self._prices[code] = _normalise_history(None)
        if self._benchmark.empty:
            try:
                self._benchmark = _normalise_history(fetch_index_history(start, end))
            except Exception:  # noqa: BLE001
                self._benchmark = _normalise_history(None)

    def history(self, code: str, start: str, end: str) -> pd.DataFrame:
        code = str(code).zfill(6)
        if code not in self._prices:
            try:
                self._prices[code] = _normalise_history(
                    fetch_price_history(code, start, end)
                )
            except Exception:  # noqa: BLE001
                self._prices[code] = _normalise_history(None)
        frame = self._prices[code]
        if frame.empty:
            return frame
        return frame[(frame["date"] >= start) & (frame["date"] <= end)].reset_index(drop=True)

    def benchmark(self, start: str, end: str) -> pd.DataFrame:
        if self._benchmark.empty:
            try:
                self._benchmark = _normalise_history(fetch_index_history(start, end))
            except Exception:  # noqa: BLE001
                self._benchmark = _normalise_history(None)
        frame = self._benchmark
        if frame.empty:
            return frame
        return frame[(frame["date"] >= start) & (frame["date"] <= end)].reset_index(drop=True)

    def bar(self, code: str, day: str) -> dict[str, Any] | None:
        start = (_date(day) - timedelta(days=30)).isoformat()
        frame = self.history(code, start, day)
        if frame.empty:
            return None
        rows = frame[frame["date"] == day]
        return rows.iloc[-1].to_dict() if not rows.empty else None

    def close_on_or_before(self, code: str, day: str) -> float | None:
        start = (_date(day) - timedelta(days=45)).isoformat()
        frame = self.history(code, start, day) if code != "CSI300" else self.benchmark(start, day)
        if frame.empty:
            return None
        return _finite(frame.iloc[-1]["close"])


def _period_cagr(
    frame: pd.DataFrame, asof: str, years: int
) -> tuple[float | None, dict[str, Any] | None]:
    if frame.empty:
        return None, None
    eligible_end = frame[frame["date"] <= asof]
    if eligible_end.empty:
        return None, None
    end = eligible_end.iloc[-1]
    target = _subtract_years(_date(asof), years).isoformat()
    eligible_start = frame[frame["date"] <= target]
    if eligible_start.empty:
        return None, None
    start = eligible_start.iloc[-1]
    start_close = _finite(start["close"])
    end_close = _finite(end["close"])
    elapsed = (_date(end["date"]) - _date(start["date"])).days / 365.2425
    if not start_close or not end_close or start_close <= 0 or elapsed <= 0:
        return None, None
    growth = end_close / start_close
    if growth <= 0:
        return None, None
    value = (growth ** (1 / elapsed) - 1) * 100
    return value, {
        "start_date": start["date"],
        "end_date": end["date"],
        "start_close": start_close,
        "end_close": end_close,
        "growth": growth,
        "elapsed_years": elapsed,
        "years": years,
    }


def compute_trailing_metrics(
    history: pd.DataFrame | None, asof: str, benchmark: pd.DataFrame | None = None
) -> dict[str, Any]:
    frame = _normalise_history(history)
    if frame.empty:
        return {
            "has_5y": False,
            "history_start": None,
            "history_end": None,
            "bars": 0,
            "cagr_1y_pct": None,
            "cagr_3y_pct": None,
            "cagr_5y_pct": None,
            "total_return_5y_pct": None,
            "max_drawdown_5y_pct": None,
            "volatility_5y_pct": None,
            "since_listing_cagr_pct": None,
            "benchmark_cagr_5y_pct": None,
            "excess_cagr_5y_pct": None,
            "history_status": "数据不足",
        }
    through = frame[frame["date"] <= asof].copy()
    if through.empty:
        through = frame.iloc[0:0].copy()
    result: dict[str, Any] = {
        "has_5y": False,
        "history_start": frame.iloc[0]["date"],
        "history_end": through.iloc[-1]["date"] if not through.empty else None,
        "bars": int(len(through)),
        "cagr_1y_pct": None,
        "cagr_3y_pct": None,
        "cagr_5y_pct": None,
        "total_return_5y_pct": None,
        "max_drawdown_5y_pct": None,
        "volatility_5y_pct": None,
        "since_listing_cagr_pct": None,
        "benchmark_cagr_5y_pct": None,
        "excess_cagr_5y_pct": None,
        "history_status": "不足五年",
    }
    if through.empty:
        return result

    cagr_1, _ = _period_cagr(frame, asof, 1)
    cagr_3, _ = _period_cagr(frame, asof, 3)
    cagr_5, window_5 = _period_cagr(frame, asof, 5)
    result["cagr_1y_pct"] = _finite(cagr_1)
    result["cagr_3y_pct"] = _finite(cagr_3)
    result["cagr_5y_pct"] = _finite(cagr_5)

    first_close = _finite(through.iloc[0]["close"])
    last_close = _finite(through.iloc[-1]["close"])
    elapsed_all = (_date(through.iloc[-1]["date"]) - _date(through.iloc[0]["date"])).days / 365.2425
    if first_close and last_close and first_close > 0 and elapsed_all > 0:
        result["since_listing_cagr_pct"] = _finite(
            ((last_close / first_close) ** (1 / elapsed_all) - 1) * 100
        )

    window = through
    if window_5 is not None:
        result["has_5y"] = True
        result["history_status"] = "完整五年"
        growth = float(window_5["growth"])
        result["total_return_5y_pct"] = _finite((growth - 1) * 100)
        window = through[
            (through["date"] >= window_5["start_date"])
            & (through["date"] <= window_5["end_date"])
        ].copy()
    closes = pd.to_numeric(window["close"], errors="coerce").dropna()
    if len(closes) >= 2 and float(closes.min()) > 0:
        peaks = closes.cummax()
        drawdowns = closes / peaks - 1
        result["max_drawdown_5y_pct"] = _finite(float(drawdowns.min()) * 100)
        daily = closes.pct_change().dropna()
        if len(daily) >= 20:
            result["volatility_5y_pct"] = _finite(
                float(daily.std(ddof=1)) * math.sqrt(252) * 100
            )

    benchmark_frame = _normalise_history(benchmark)
    bench_5, _ = _period_cagr(benchmark_frame, asof, 5)
    result["benchmark_cagr_5y_pct"] = _finite(bench_5)
    if cagr_5 is not None and bench_5 is not None:
        result["excess_cagr_5y_pct"] = _finite(cagr_5 - bench_5)
    return result


def compute_forward_metrics(
    history: pd.DataFrame | None,
    selection_date: str,
    market_date: str,
    benchmark: pd.DataFrame | None = None,
) -> dict[str, Any]:
    frame = _normalise_history(history)
    milestones = {
        f"{days}d": {"trading_days": days, "matured": False, "return_pct": None, "date": None}
        for days in FORWARD_MILESTONES
    }
    if frame.empty:
        return {
            "status": "数据不足",
            "entry_date": None,
            "entry_open": None,
            "last_date": None,
            "current_return_pct": None,
            "max_drawdown_pct": None,
            "milestones": milestones,
            "benchmark_return_pct": None,
            "excess_return_pct": None,
        }
    future = frame[frame["date"] > selection_date].reset_index(drop=True)
    if future.empty:
        return {
            "status": "待下一交易日",
            "entry_date": None,
            "entry_open": None,
            "last_date": None,
            "current_return_pct": None,
            "max_drawdown_pct": None,
            "milestones": milestones,
            "benchmark_return_pct": None,
            "excess_return_pct": None,
        }
    valid = future[pd.to_numeric(future["open"], errors="coerce") > 0]
    if valid.empty:
        return {
            "status": "等待有效开盘价",
            "entry_date": None,
            "entry_open": None,
            "last_date": None,
            "current_return_pct": None,
            "max_drawdown_pct": None,
            "milestones": milestones,
            "benchmark_return_pct": None,
            "excess_return_pct": None,
        }
    entry = valid.iloc[0]
    entry_index = int(frame.index[frame["date"] == entry["date"]][0])
    entry_open = float(entry["open"])
    through = future[future["date"] <= market_date]
    if through.empty:
        status = "待下一交易日"
        last = entry
    else:
        last = through.iloc[-1]
        status = "跟踪中"
    current_return = (float(last["close"]) / entry_open - 1) * 100
    for days in FORWARD_MILESTONES:
        target_index = entry_index + days
        if target_index < len(frame) and frame.iloc[target_index]["date"] <= market_date:
            row = frame.iloc[target_index]
            milestones[f"{days}d"] = {
                "trading_days": days,
                "matured": True,
                "return_pct": _finite((float(row["close"]) / entry_open - 1) * 100),
                "date": row["date"],
            }
    prices = through[pd.to_numeric(through["close"], errors="coerce") > 0]["close"]
    max_drawdown = None
    if not prices.empty:
        values = pd.concat(
            [pd.Series([entry_open]), pd.to_numeric(prices, errors="coerce")],
            ignore_index=True,
        )
        max_drawdown = _finite(float((values / values.cummax() - 1).min()) * 100)

    benchmark_return = None
    bench = _normalise_history(benchmark)
    if not bench.empty:
        bench_future = bench[bench["date"] > selection_date]
        if not bench_future.empty:
            bench_entry_row = bench_future.iloc[0]
            bench_end = bench[(bench["date"] > bench_entry_row["date"]) & (bench["date"] <= market_date)]
            if not bench_end.empty:
                bench_entry = _finite(bench_entry_row["close"])
                if bench_entry and bench_entry > 0:
                    benchmark_return = _finite((float(bench_end.iloc[-1]["close"]) / bench_entry - 1) * 100)
    return {
        "status": status,
        "entry_date": entry["date"],
        "entry_open": _finite(entry_open),
        "last_date": last["date"],
        "current_return_pct": _finite(current_return),
        "max_drawdown_pct": max_drawdown,
        "milestones": milestones,
        "benchmark_return_pct": benchmark_return,
        "excess_return_pct": _finite(current_return - benchmark_return)
        if benchmark_return is not None
        else None,
    }


SCHEMA = """
CREATE TABLE IF NOT EXISTS engine_state (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS screen_snapshots (
  snapshot_date TEXT PRIMARY KEY,
  generated_at TEXT,
  ingested_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS combos (
  combo_id TEXT PRIMARY KEY,
  expert_ids_json TEXT NOT NULL,
  display_name TEXT NOT NULL,
  first_seen_date TEXT NOT NULL,
  last_seen_date TEXT NOT NULL,
  occurrence_count INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS observations (
  snapshot_date TEXT NOT NULL,
  combo_id TEXT NOT NULL,
  code TEXT NOT NULL,
  name TEXT NOT NULL,
  final_rank INTEGER,
  expert_hits INTEGER,
  expert_ids_json TEXT NOT NULL,
  PRIMARY KEY (snapshot_date, code)
);
CREATE INDEX IF NOT EXISTS idx_observations_combo_date
  ON observations(combo_id, snapshot_date);
CREATE TABLE IF NOT EXISTS accounts (
  account_id TEXT PRIMARY KEY,
  combo_id TEXT NOT NULL,
  horizon_key TEXT NOT NULL,
  initial_cash REAL NOT NULL,
  cash REAL NOT NULL,
  status TEXT NOT NULL,
  inception_signal_date TEXT NOT NULL,
  entry_exec_date TEXT,
  actual_entry_date TEXT,
  next_review_anchor TEXT,
  next_review_date TEXT,
  benchmark_start_close REAL,
  last_nav_date TEXT,
  created_at TEXT NOT NULL,
  UNIQUE (combo_id, horizon_key)
);
CREATE TABLE IF NOT EXISTS positions (
  account_id TEXT NOT NULL,
  code TEXT NOT NULL,
  name TEXT NOT NULL,
  shares REAL NOT NULL,
  cost_basis REAL NOT NULL,
  first_entry_date TEXT NOT NULL,
  updated_date TEXT NOT NULL,
  status TEXT NOT NULL,
  PRIMARY KEY (account_id, code)
);
CREATE TABLE IF NOT EXISTS trades (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  account_id TEXT NOT NULL,
  trade_date TEXT NOT NULL,
  signal_date TEXT,
  code TEXT NOT NULL,
  name TEXT NOT NULL,
  side TEXT NOT NULL,
  price REAL NOT NULL,
  shares REAL NOT NULL,
  gross_amount REAL NOT NULL,
  fee REAL NOT NULL,
  net_cash REAL NOT NULL,
  reason TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_trades_account_date ON trades(account_id, trade_date);
CREATE TABLE IF NOT EXISTS rebalances (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  account_id TEXT NOT NULL,
  due_date TEXT NOT NULL,
  signal_date TEXT,
  target_codes_json TEXT NOT NULL,
  sold_codes_json TEXT NOT NULL,
  held_codes_json TEXT NOT NULL,
  bought_codes_json TEXT NOT NULL,
  pending_sell_codes_json TEXT NOT NULL,
  skipped_buy_codes_json TEXT NOT NULL,
  cash_before REAL NOT NULL,
  cash_after REAL NOT NULL,
  fees REAL NOT NULL,
  status TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE (account_id, due_date)
);
CREATE TABLE IF NOT EXISTS nav_history (
  account_id TEXT NOT NULL,
  date TEXT NOT NULL,
  nav REAL NOT NULL,
  cash REAL NOT NULL,
  holdings_value REAL NOT NULL,
  daily_return_pct REAL NOT NULL,
  cumulative_return_pct REAL NOT NULL,
  drawdown_pct REAL NOT NULL,
  benchmark_nav REAL,
  benchmark_cumulative_pct REAL,
  trading_days INTEGER NOT NULL,
  PRIMARY KEY (account_id, date)
);
CREATE TABLE IF NOT EXISTS stock_history_metrics (
  snapshot_date TEXT NOT NULL,
  code TEXT NOT NULL,
  history_start TEXT,
  history_end TEXT,
  bars INTEGER,
  has_5y INTEGER NOT NULL,
  cagr_1y_pct REAL,
  cagr_3y_pct REAL,
  cagr_5y_pct REAL,
  total_return_5y_pct REAL,
  max_drawdown_5y_pct REAL,
  volatility_5y_pct REAL,
  since_listing_cagr_pct REAL,
  benchmark_cagr_5y_pct REAL,
  excess_cagr_5y_pct REAL,
  history_status TEXT,
  PRIMARY KEY (snapshot_date, code)
);
"""


class TrackingEngine:
    def __init__(
        self,
        db_path: Path | str = TRACKING_DB_PATH,
        market: MarketDataGateway | None = None,
        initial_capital: float = INITIAL_CAPITAL,
        fee_rate: float = ONE_WAY_FEE_RATE,
        horizons: Iterable[dict[str, Any]] = HORIZONS,
        export_dir: Path | str = EXPORT_DIR,
    ) -> None:
        self.db_path = Path(db_path)
        self.market = market or MarketDataGateway()
        self.initial_capital = float(initial_capital)
        self.fee_rate = float(fee_rate)
        self.horizons = tuple(horizons)
        self.export_dir = Path(export_dir)
        self.export_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self.session() as conn:
            conn.executescript(SCHEMA)

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=30000")
        return conn

    @contextmanager
    def session(self):
        conn = self.connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    @staticmethod
    def _state(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
        row = conn.execute("SELECT value FROM engine_state WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    @staticmethod
    def _set_state(conn: sqlite3.Connection, key: str, value: str) -> None:
        conn.execute(
            "INSERT INTO engine_state(key,value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )

    def _expert_signature(self, row: dict[str, Any]) -> tuple[list[str], str]:
        raw = row.get("expert_names_list")
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except json.JSONDecodeError:
                raw = [item for item in raw.replace("＋", "、").split("、") if item]
        if not isinstance(raw, list):
            raw = [
                item.strip()
                for item in str(row.get("expert_names") or "").split("、")
                if item.strip()
            ]
        ids = {
            SHORT_NAME_TO_ID.get(str(item).strip())
            for item in raw
            if SHORT_NAME_TO_ID.get(str(item).strip())
        }
        ordered = [expert_id for expert_id in EXPERT_ORDER if expert_id in ids]
        if not ordered:
            return [], "second_stage_only"
        return ordered, "__".join(ordered)

    def _ingest_snapshot(
        self, conn: sqlite3.Connection, dashboard: dict[str, Any]
    ) -> tuple[str, list[str]]:
        snapshot = _iso(dashboard["snapshot_date"])
        now = datetime.now().isoformat(timespec="seconds")
        conn.execute(
            "INSERT INTO screen_snapshots(snapshot_date,generated_at,ingested_at) "
            "VALUES(?,?,?) ON CONFLICT(snapshot_date) DO UPDATE SET "
            "generated_at=excluded.generated_at",
            (snapshot, str(dashboard.get("generated_at") or ""), now),
        )
        newly_discovered: list[str] = []
        for row in dashboard.get("final_pool") or []:
            code = str(row.get("code") or "").zfill(6)
            if not code.strip("0"):
                continue
            expert_ids, combo_id = self._expert_signature(row)
            existing = conn.execute(
                "SELECT combo_id FROM combos WHERE combo_id=?", (combo_id,)
            ).fetchone()
            if not existing:
                display = (
                    "＋".join(EXPERT_BY_ID[item].short_name for item in expert_ids)
                    if expert_ids
                    else "二阶段评分补入"
                )
                conn.execute(
                    "INSERT INTO combos(combo_id,expert_ids_json,display_name,first_seen_date,"
                    "last_seen_date,occurrence_count,created_at,updated_at) "
                    "VALUES(?,?,?,?,?,?,?,?)",
                    (
                        combo_id,
                        json.dumps(expert_ids, ensure_ascii=False),
                        display,
                        snapshot,
                        snapshot,
                        0,
                        now,
                        now,
                    ),
                )
                newly_discovered.append(combo_id)
            conn.execute(
                "INSERT INTO observations(snapshot_date,combo_id,code,name,final_rank,"
                "expert_hits,expert_ids_json) VALUES(?,?,?,?,?,?,?) "
                "ON CONFLICT(snapshot_date,code) DO UPDATE SET "
                "combo_id=excluded.combo_id,name=excluded.name,final_rank=excluded.final_rank,"
                "expert_hits=excluded.expert_hits,expert_ids_json=excluded.expert_ids_json",
                (
                    snapshot,
                    combo_id,
                    code,
                    str(row.get("name") or code),
                    int(row.get("final_rank") or 0) or None,
                    int(row.get("expert_hits") or len(expert_ids)),
                    json.dumps(expert_ids, ensure_ascii=False),
                ),
            )
        conn.execute(
            "UPDATE combos SET last_seen_date=?, updated_at=? WHERE combo_id IN "
            "(SELECT DISTINCT combo_id FROM observations WHERE snapshot_date=?)",
            (snapshot, now, snapshot),
        )
        conn.execute(
            "UPDATE combos SET occurrence_count=(SELECT COUNT(DISTINCT snapshot_date) "
            "FROM observations observations_alias "
            "WHERE observations_alias.combo_id=combos.combo_id)"
        )
        conn.execute(
            "UPDATE combos SET first_seen_date=(SELECT MIN(snapshot_date) FROM observations "
            "WHERE observations.combo_id=combos.combo_id), "
            "last_seen_date=(SELECT MAX(snapshot_date) FROM observations "
            "WHERE observations.combo_id=combos.combo_id)"
        )
        return snapshot, newly_discovered

    def _trade_calendar(self, start: str, end: str) -> list[str]:
        values = [item for item in self.market.calendar() if start <= item <= end]
        return sorted(set(values))

    def _next_trade_date(self, after: str) -> str | None:
        for item in self.market.calendar():
            if item > after:
                return item
        return None

    def _roll_review_date(self, anchor: str, horizon: dict[str, Any]) -> str | None:
        nominal = _date(anchor)
        if horizon.get("days"):
            nominal = nominal + timedelta(days=int(horizon["days"]))
            if horizon["key"] == "1w":
                nominal += timedelta(days=(7 - nominal.weekday()) % 7)
        else:
            nominal = _add_months(nominal, int(horizon["months"]))
        for item in self.market.calendar():
            if item >= nominal.isoformat():
                return item
        # 交易所日历通常只发布到当前日期附近，未来日期先按工作日估算；
        # 实际结算时按下一个已确认交易日触发。
        estimate = nominal
        while estimate.weekday() >= 5:
            estimate += timedelta(days=1)
        return estimate.isoformat()

    def _create_accounts(self, conn: sqlite3.Connection, snapshot: str) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        entry_date = self._next_trade_date(snapshot)
        combos = [row["combo_id"] for row in conn.execute("SELECT combo_id FROM combos")]
        for combo_id in combos:
            for horizon in self.horizons:
                account_id = f"{combo_id}__{horizon['key']}"
                conn.execute(
                    "INSERT OR IGNORE INTO accounts(account_id,combo_id,horizon_key,"
                    "initial_cash,cash,status,inception_signal_date,entry_exec_date,"
                    "created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                    (
                        account_id,
                        combo_id,
                        horizon["key"],
                        self.initial_capital,
                        self.initial_capital,
                        "pending_entry",
                        snapshot,
                        entry_date,
                        now,
                    ),
                )
                conn.execute(
                    "INSERT OR IGNORE INTO nav_history(account_id,date,nav,cash,"
                    "holdings_value,daily_return_pct,cumulative_return_pct,drawdown_pct,"
                    "benchmark_nav,benchmark_cumulative_pct,trading_days) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (account_id, snapshot, 1.0, self.initial_capital, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0),
                )

    def _observation_targets(
        self, conn: sqlite3.Connection, combo_id: str, snapshot: str
    ) -> list[sqlite3.Row]:
        return list(
            conn.execute(
                "SELECT code,name,final_rank FROM observations "
                "WHERE combo_id=? AND snapshot_date=? ORDER BY COALESCE(final_rank,999),code",
                (combo_id, snapshot),
            )
        )

    @staticmethod
    def _valid_open(bar: dict[str, Any] | None) -> float | None:
        if not bar:
            return None
        price = _finite(bar.get("open"))
        return price if price and price > 0 else None

    def _insert_trade(
        self,
        conn: sqlite3.Connection,
        account_id: str,
        day: str,
        signal_date: str | None,
        code: str,
        name: str,
        side: str,
        price: float,
        shares: float,
        gross: float,
        fee: float,
        reason: str,
    ) -> None:
        net_cash = -(gross + fee) if side == "BUY" else gross - fee
        conn.execute(
            "INSERT INTO trades(account_id,trade_date,signal_date,code,name,side,price,"
            "shares,gross_amount,fee,net_cash,reason,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                account_id,
                day,
                signal_date,
                code,
                name,
                side,
                price,
                shares,
                gross,
                fee,
                net_cash,
                reason,
                datetime.now().isoformat(timespec="seconds"),
            ),
        )

    def _enter_account(self, conn: sqlite3.Connection, account: sqlite3.Row, day: str) -> None:
        targets = self._observation_targets(
            conn, account["combo_id"], account["inception_signal_date"]
        )
        cash = float(account["cash"])
        allocation = cash / len(targets) if targets else 0.0
        purchased = 0
        for target in targets:
            code = target["code"]
            price = self._valid_open(self.market.bar(code, day))
            if price is None:
                continue
            gross = allocation / (1 + self.fee_rate)
            shares = gross / price
            fee = allocation - gross
            conn.execute(
                "INSERT INTO positions(account_id,code,name,shares,cost_basis,"
                "first_entry_date,updated_date,status) VALUES(?,?,?,?,?,?,?,?) "
                "ON CONFLICT(account_id,code) DO UPDATE SET shares=excluded.shares,"
                "cost_basis=excluded.cost_basis,updated_date=excluded.updated_date,status='normal'",
                (account["account_id"], code, target["name"], shares, allocation, day, day, "normal"),
            )
            self._insert_trade(
                conn,
                account["account_id"],
                day,
                account["inception_signal_date"],
                code,
                target["name"],
                "BUY",
                price,
                shares,
                gross,
                fee,
                "首次建仓",
            )
            cash -= allocation
            purchased += 1
        horizon = HORIZON_BY_KEY[account["horizon_key"]]
        next_due = self._future_review_date(
            account["inception_signal_date"], horizon, day
        )
        conn.execute(
            "UPDATE accounts SET cash=?,status='active',actual_entry_date=?,"
            "next_review_anchor=?,next_review_date=?,benchmark_start_close=? "
            "WHERE account_id=?",
            (
                max(cash, 0.0),
                day,
                next_due,
                next_due,
                self.market.close_on_or_before("CSI300", day),
                account["account_id"],
            ),
        )

    def _future_review_date(
        self, current_anchor: str | None, horizon: dict[str, Any], after: str
    ) -> str | None:
        anchor = current_anchor
        while anchor:
            due = self._roll_review_date(anchor, horizon)
            if due and due > after:
                return due
            if not due:
                return None
            anchor = due
        return None

    def _sell_position(
        self,
        conn: sqlite3.Connection,
        account: sqlite3.Row | dict[str, Any],
        position: sqlite3.Row,
        day: str,
        reason: str,
        signal_date: str | None = None,
    ) -> tuple[bool, float]:
        price = self._valid_open(self.market.bar(position["code"], day))
        if price is None:
            return False, 0.0
        shares = float(position["shares"])
        gross = shares * price
        fee = gross * self.fee_rate
        conn.execute(
            "DELETE FROM positions WHERE account_id=? AND code=?",
            (account["account_id"], position["code"]),
        )
        conn.execute(
            "UPDATE accounts SET cash=cash+? WHERE account_id=?",
            (gross - fee, account["account_id"]),
        )
        self._insert_trade(
            conn,
            account["account_id"],
            day,
            signal_date,
            position["code"],
            position["name"],
            "SELL",
            price,
            shares,
            gross,
            fee,
            reason,
        )
        return True, fee

    def _scheduled_review(self, conn: sqlite3.Connection, account: sqlite3.Row, day: str) -> None:
        signal = conn.execute(
            "SELECT MAX(snapshot_date) AS value FROM screen_snapshots WHERE snapshot_date<?",
            (day,),
        ).fetchone()["value"]
        target_rows = (
            self._observation_targets(conn, account["combo_id"], signal) if signal else []
        )
        targets = {row["code"]: row for row in target_rows}
        held = list(
            conn.execute(
                "SELECT * FROM positions WHERE account_id=? AND shares>0",
                (account["account_id"],),
            )
        )
        cash_before = float(account["cash"])
        fees = 0.0
        sold: list[str] = []
        pending: list[str] = []
        retained: list[str] = []
        for position in held:
            if position["code"] in targets:
                retained.append(position["code"])
                conn.execute(
                    "UPDATE positions SET status='normal',updated_date=? "
                    "WHERE account_id=? AND code=?",
                    (day, account["account_id"], position["code"]),
                )
                continue
            ok, fee = self._sell_position(
                conn, account, position, day, "周期退出", signal_date=signal
            )
            fees += fee
            if ok:
                sold.append(position["code"])
            else:
                pending.append(position["code"])
                conn.execute(
                    "UPDATE positions SET status='pending_sell',updated_date=? "
                    "WHERE account_id=? AND code=?",
                    (day, account["account_id"], position["code"]),
                )

        cash_after_sells = float(
            conn.execute(
                "SELECT cash FROM accounts WHERE account_id=?", (account["account_id"],)
            ).fetchone()["cash"]
        )
        held_codes = {
            row["code"]
            for row in conn.execute(
                "SELECT code FROM positions WHERE account_id=?", (account["account_id"],)
            )
        }
        new_targets = [row for code, row in targets.items() if code not in held_codes]
        allocation = cash_after_sells / len(new_targets) if new_targets else 0.0
        bought: list[str] = []
        skipped: list[str] = []
        cash = cash_after_sells
        for target in new_targets:
            code = target["code"]
            price = self._valid_open(self.market.bar(code, day))
            if price is None:
                skipped.append(code)
                continue
            gross = allocation / (1 + self.fee_rate)
            shares = gross / price
            fee = allocation - gross
            conn.execute(
                "INSERT INTO positions(account_id,code,name,shares,cost_basis,"
                "first_entry_date,updated_date,status) VALUES(?,?,?,?,?,?,?,?) "
                "ON CONFLICT(account_id,code) DO UPDATE SET shares=excluded.shares,"
                "cost_basis=excluded.cost_basis,updated_date=excluded.updated_date,status='normal'",
                (account["account_id"], code, target["name"], shares, allocation, day, day, "normal"),
            )
            self._insert_trade(
                conn,
                account["account_id"],
                day,
                signal,
                code,
                target["name"],
                "BUY",
                price,
                shares,
                gross,
                fee,
                "周期新增",
            )
            cash -= allocation
            fees += fee
            bought.append(code)
        remaining = conn.execute(
            "SELECT COUNT(*) AS value FROM positions WHERE account_id=? AND shares>0",
            (account["account_id"],),
        ).fetchone()["value"]
        new_status = "active" if remaining else "dormant"
        horizon = HORIZON_BY_KEY[account["horizon_key"]]
        next_due = self._future_review_date(account["next_review_anchor"], horizon, day)
        conn.execute("UPDATE accounts SET cash=?,status=?,next_review_date=? WHERE account_id=?",
                     (max(cash, 0.0), new_status, next_due, account["account_id"]))
        status_text = "部分待处理" if pending or skipped else "已结算"
        conn.execute(
            "INSERT OR IGNORE INTO rebalances(account_id,due_date,signal_date,target_codes_json,"
            "sold_codes_json,held_codes_json,bought_codes_json,pending_sell_codes_json,"
            "skipped_buy_codes_json,cash_before,cash_after,fees,status,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                account["account_id"],
                day,
                signal,
                json.dumps(sorted(targets), ensure_ascii=False),
                json.dumps(sorted(sold), ensure_ascii=False),
                json.dumps(sorted(retained), ensure_ascii=False),
                json.dumps(sorted(bought), ensure_ascii=False),
                json.dumps(sorted(pending), ensure_ascii=False),
                json.dumps(sorted(skipped), ensure_ascii=False),
                cash_before,
                max(cash, 0.0),
                fees,
                status_text,
                datetime.now().isoformat(timespec="seconds"),
            ),
        )

    def _retry_pending_sells(
        self, conn: sqlite3.Connection, account: sqlite3.Row, day: str
    ) -> None:
        pending = list(
            conn.execute(
                "SELECT * FROM positions WHERE account_id=? AND status='pending_sell'",
                (account["account_id"],),
            )
        )
        for position in pending:
            ok, _ = self._sell_position(conn, account, position, day, "复牌补卖")

    def _mark_nav(self, conn: sqlite3.Connection, account: sqlite3.Row, day: str) -> None:
        if not account["actual_entry_date"] or day < account["actual_entry_date"]:
            return
        positions = list(
            conn.execute(
                "SELECT * FROM positions WHERE account_id=? AND shares>0",
                (account["account_id"],),
            )
        )
        holdings_value = 0.0
        for position in positions:
            close = self.market.close_on_or_before(position["code"], day)
            if close is not None:
                holdings_value += float(position["shares"]) * close
        current_cash = float(
            conn.execute(
                "SELECT cash FROM accounts WHERE account_id=?", (account["account_id"],)
            ).fetchone()["cash"]
        )
        raw_nav = current_cash + holdings_value
        nav = raw_nav / self.initial_capital
        previous = conn.execute(
            "SELECT nav,trading_days FROM nav_history WHERE account_id=? AND date<? "
            "ORDER BY date DESC LIMIT 1",
            (account["account_id"], day),
        ).fetchone()
        previous_nav = float(previous["nav"]) if previous else 1.0
        trading_days = int(previous["trading_days"]) + 1 if previous else 1
        daily_return = (nav / previous_nav - 1) * 100 if previous_nav else 0.0
        peak_row = conn.execute(
            "SELECT MAX(nav) AS value FROM nav_history WHERE account_id=? AND date<=?",
            (account["account_id"], day),
        ).fetchone()
        peak = max(float(peak_row["value"] or nav), nav)
        drawdown = (nav / peak - 1) * 100 if peak else 0.0
        benchmark_nav = None
        benchmark_cumulative = None
        start_close = _finite(account["benchmark_start_close"])
        current_benchmark = self.market.close_on_or_before("CSI300", day)
        if start_close and current_benchmark:
            benchmark_nav = current_benchmark / start_close
            benchmark_cumulative = (benchmark_nav - 1) * 100
        conn.execute(
            "INSERT INTO nav_history(account_id,date,nav,cash,holdings_value,daily_return_pct,"
            "cumulative_return_pct,drawdown_pct,benchmark_nav,benchmark_cumulative_pct,"
            "trading_days) VALUES(?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(account_id,date) DO UPDATE SET nav=excluded.nav,cash=excluded.cash,"
            "holdings_value=excluded.holdings_value,daily_return_pct=excluded.daily_return_pct,"
            "cumulative_return_pct=excluded.cumulative_return_pct,drawdown_pct=excluded.drawdown_pct,"
            "benchmark_nav=excluded.benchmark_nav,benchmark_cumulative_pct=excluded.benchmark_cumulative_pct,"
            "trading_days=excluded.trading_days",
            (
                account["account_id"],
                day,
                nav,
                current_cash,
                holdings_value,
                daily_return,
                (nav - 1) * 100,
                drawdown,
                benchmark_nav,
                benchmark_cumulative,
                trading_days,
            ),
        )
        conn.execute(
            "UPDATE accounts SET last_nav_date=? WHERE account_id=?",
            (day, account["account_id"]),
        )

    def _process_date(self, conn: sqlite3.Connection, day: str) -> None:
        accounts = list(conn.execute("SELECT * FROM accounts ORDER BY account_id"))
        for account in accounts:
            if (
                account["status"] == "pending_entry"
                and not account["actual_entry_date"]
                and account["entry_exec_date"]
                and day >= account["entry_exec_date"]
            ):
                self._enter_account(conn, account, day)
                account = conn.execute(
                    "SELECT * FROM accounts WHERE account_id=?", (account["account_id"],)
                ).fetchone()
            if account["actual_entry_date"] and day >= account["actual_entry_date"]:
                if account["next_review_date"] == day and account["status"] == "active":
                    self._scheduled_review(conn, account, day)
                elif account["status"] == "active":
                    self._retry_pending_sells(conn, account, day)
                self._mark_nav(conn, account, day)

    def _store_history_metrics(
        self, conn: sqlite3.Connection, snapshot: str, benchmark: pd.DataFrame
    ) -> None:
        rows = list(
            conn.execute(
                "SELECT code FROM observations WHERE snapshot_date=? ORDER BY code", (snapshot,)
            )
        )
        for row in rows:
            code = row["code"]
            metrics = compute_trailing_metrics(self.market.history(code, "1900-01-01", snapshot), snapshot, benchmark)
            conn.execute(
                "INSERT INTO stock_history_metrics(snapshot_date,code,history_start,history_end,"
                "bars,has_5y,cagr_1y_pct,cagr_3y_pct,cagr_5y_pct,total_return_5y_pct,"
                "max_drawdown_5y_pct,volatility_5y_pct,since_listing_cagr_pct,"
                "benchmark_cagr_5y_pct,excess_cagr_5y_pct,history_status) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(snapshot_date,code) DO UPDATE SET history_start=excluded.history_start,"
                "history_end=excluded.history_end,bars=excluded.bars,has_5y=excluded.has_5y,"
                "cagr_1y_pct=excluded.cagr_1y_pct,cagr_3y_pct=excluded.cagr_3y_pct,"
                "cagr_5y_pct=excluded.cagr_5y_pct,total_return_5y_pct=excluded.total_return_5y_pct,"
                "max_drawdown_5y_pct=excluded.max_drawdown_5y_pct,"
                "volatility_5y_pct=excluded.volatility_5y_pct,"
                "since_listing_cagr_pct=excluded.since_listing_cagr_pct,"
                "benchmark_cagr_5y_pct=excluded.benchmark_cagr_5y_pct,"
                "excess_cagr_5y_pct=excluded.excess_cagr_5y_pct,history_status=excluded.history_status",
                (
                    snapshot,
                    code,
                    metrics.get("history_start"),
                    metrics.get("history_end"),
                    metrics.get("bars"),
                    int(bool(metrics.get("has_5y"))),
                    metrics.get("cagr_1y_pct"),
                    metrics.get("cagr_3y_pct"),
                    metrics.get("cagr_5y_pct"),
                    metrics.get("total_return_5y_pct"),
                    metrics.get("max_drawdown_5y_pct"),
                    metrics.get("volatility_5y_pct"),
                    metrics.get("since_listing_cagr_pct"),
                    metrics.get("benchmark_cagr_5y_pct"),
                    metrics.get("excess_cagr_5y_pct"),
                    metrics.get("history_status"),
                ),
            )

    def sync(
        self, dashboard: dict[str, Any], market_date: str | None = None
    ) -> dict[str, Any]:
        snapshot = _iso(dashboard["snapshot_date"])
        market_day = _iso(market_date or snapshot)
        if market_day < snapshot:
            market_day = snapshot
        with self._lock, self.session() as conn:
            self._ingest_snapshot(conn, dashboard)
            if self._state(conn, "tracking_started_snapshot") is None:
                self._set_state(conn, "tracking_started_snapshot", snapshot)
                self._set_state(conn, "last_processed_date", snapshot)
            self._create_accounts(conn, snapshot)
            conn.commit()
            earliest = conn.execute(
                "SELECT MIN(snapshot_date) AS value FROM screen_snapshots"
            ).fetchone()["value"]
            start = (
                _date(earliest) - timedelta(days=365 * TRACKING_START_HISTORY_YEARS + 20)
            ).isoformat()
            codes = [
                row["code"]
                for row in conn.execute("SELECT DISTINCT code FROM observations ORDER BY code")
            ]
            self.market.prefetch(codes, start, market_day)
            benchmark_full = self.market.benchmark(start, market_day)
            self._store_history_metrics(conn, snapshot, benchmark_full)
            last_processed = self._state(conn, "last_processed_date", snapshot) or snapshot
            for day in self._trade_calendar(last_processed, market_day):
                if day <= last_processed:
                    continue
                self._process_date(conn, day)
                self._set_state(conn, "last_processed_date", day)
            if market_day > (self._state(conn, "market_date") or ""):
                self._set_state(conn, "market_date", market_day)
            conn.commit()
        return self.export(snapshot, market_day)

    @staticmethod
    def _account_metrics(conn: sqlite3.Connection, account: sqlite3.Row) -> dict[str, Any]:
        history = list(
            conn.execute(
                "SELECT * FROM nav_history WHERE account_id=? ORDER BY date",
                (account["account_id"],),
            )
        )
        if not history:
            return {}
        latest = history[-1]
        trading_days = int(latest["trading_days"])
        annualized = None
        volatility = None
        if trading_days >= 20:
            elapsed = (_date(latest["date"]) - _date(account["actual_entry_date"] or account["inception_signal_date"])).days / 365.2425
            if elapsed > 0 and float(latest["nav"]) > 0:
                annualized = (float(latest["nav"]) ** (1 / elapsed) - 1) * 100
            returns = pd.Series([float(row["daily_return_pct"]) / 100 for row in history[1:]])
            if len(returns) >= 2:
                volatility = float(returns.std(ddof=1)) * math.sqrt(252) * 100
        return {
            "latest_date": latest["date"],
            "nav": _finite(latest["nav"]),
            "cash": _finite(latest["cash"]),
            "holdings_value": _finite(latest["holdings_value"]),
            "cash_weight_pct": _finite(
                float(latest["cash"])
                / (float(latest["nav"]) * float(account["initial_cash"]))
                * 100
            )
            if float(latest["nav"]) > 0 and float(account["initial_cash"]) > 0
            else None,
            "daily_return_pct": _finite(latest["daily_return_pct"]),
            "cumulative_return_pct": _finite(latest["cumulative_return_pct"]),
            "drawdown_pct": _finite(latest["drawdown_pct"]),
            "annualized_return_pct": _finite(annualized),
            "volatility_pct": _finite(volatility),
            "benchmark_nav": _finite(latest["benchmark_nav"]),
            "benchmark_cumulative_pct": _finite(latest["benchmark_cumulative_pct"]),
            "excess_return_pct": _finite(
                float(latest["cumulative_return_pct"]) - float(latest["benchmark_cumulative_pct"])
            )
            if latest["benchmark_cumulative_pct"] is not None
            else None,
            "trading_days": trading_days,
        }

    def _summary(self, conn: sqlite3.Connection, snapshot: str, market_day: str) -> dict[str, Any]:
        combos = []
        for combo in conn.execute("SELECT * FROM combos ORDER BY first_seen_date,combo_id"):
            combo_id = combo["combo_id"]
            expert_ids = json.loads(combo["expert_ids_json"])
            accounts = []
            statuses = []
            for account in conn.execute(
                "SELECT * FROM accounts WHERE combo_id=? ORDER BY account_id", (combo_id,)
            ):
                metrics = self._account_metrics(conn, account)
                accounts.append(
                    {
                        "account_id": account["account_id"],
                        "horizon_key": account["horizon_key"],
                        "horizon_label": HORIZON_BY_KEY[account["horizon_key"]]["label"],
                        "status": account["status"],
                        "inception_signal_date": account["inception_signal_date"],
                        "entry_exec_date": account["entry_exec_date"],
                        "actual_entry_date": account["actual_entry_date"],
                        "next_review_date": account["next_review_date"],
                        **metrics,
                    }
                )
                statuses.append(account["status"])
            eligible = [
                item for item in accounts
                if item.get("annualized_return_pct") is not None
            ]
            best = max(eligible, key=lambda item: item.get("cumulative_return_pct") or -1e9) if eligible else None
            latest_obs = conn.execute(
                "SELECT * FROM observations WHERE combo_id=? ORDER BY snapshot_date DESC,"
                "COALESCE(final_rank,999),code", (combo_id,)
            ).fetchall()
            latest_date = latest_obs[0]["snapshot_date"] if latest_obs else None
            latest_stocks = [dict(row) for row in latest_obs if row["snapshot_date"] == latest_date]
            combos.append(
                {
                    "combo_id": combo_id,
                    "display_name": combo["display_name"],
                    "expert_ids": expert_ids,
                    "expert_count": len(expert_ids),
                    "first_seen_date": combo["first_seen_date"],
                    "last_seen_date": combo["last_seen_date"],
                    "occurrence_count": combo["occurrence_count"],
                    "is_new": combo["first_seen_date"] == snapshot,
                    "seen_today": combo["last_seen_date"] == snapshot,
                    "latest_observation_date": latest_date,
                    "latest_stocks": [
                        {"code": row["code"], "name": row["name"], "final_rank": row["final_rank"]}
                        for row in latest_stocks
                    ],
                    "status": "pending" if any(item == "pending_entry" for item in statuses)
                    else "active" if any(item == "active" for item in statuses)
                    else "dormant",
                    "accounts": accounts,
                    "best_horizon_key": best["horizon_key"] if best else None,
                }
            )
        today_rows = [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM observations WHERE snapshot_date=? "
                "ORDER BY COALESCE(final_rank,999),code",
                (snapshot,),
            )
        ]
        counts = {
            "observed_combos": len(combos),
            "new_combos": sum(1 for item in combos if item["is_new"]),
            "active_combos": sum(1 for item in combos if item["status"] == "active"),
            "pending_combos": sum(1 for item in combos if item["status"] == "pending"),
            "dormant_combos": sum(1 for item in combos if item["status"] == "dormant"),
            "observed_picks": conn.execute("SELECT COUNT(*) AS value FROM observations").fetchone()["value"],
            "today_stocks": len(today_rows),
            "accounts": conn.execute("SELECT COUNT(*) AS value FROM accounts").fetchone()["value"],
            "trades": conn.execute("SELECT COUNT(*) AS value FROM trades").fetchone()["value"],
        }
        return {
            "snapshot_date": snapshot,
            "market_date": market_day,
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "counts": counts,
            "today_stocks": today_rows,
            "combos": combos,
            "initial_capital": self.initial_capital,
            "fee_rate": self.fee_rate,
            "horizons": [dict(item) for item in self.horizons],
            "methodology": {
                "combos": "只登记正式优选Top6中实际出现的专家支持集合；相同集合沿用同一组合档案。",
                "execution": "筛选日收盘后生成名单，下一交易日开盘结算；连续保留的股票不调整份额。",
                "cash": "每次新增股票时，把当时可用现金等额分配给新增股票；无有效开盘价则保留现金。",
                "fees": "买卖均按成交金额单边收取2‰，不计最低佣金，允许小数份额。",
                "prices": "模拟账本使用腾讯前复权日线作为总回报单位，现金分红视同再投资；不是实际券商账本。",
                "forward": "年化收益仅在至少20个净值日后显示；更短样本只展示累计表现。",
            },
        }

    def _detail(self, conn: sqlite3.Connection, combo_id: str) -> dict[str, Any] | None:
        combo = conn.execute("SELECT * FROM combos WHERE combo_id=?", (combo_id,)).fetchone()
        if not combo:
            return None
        expert_ids = json.loads(combo["expert_ids_json"])
        observation_rows = list(
            conn.execute(
                "SELECT * FROM observations WHERE combo_id=? ORDER BY snapshot_date DESC,"
                "COALESCE(final_rank,999),code",
                (combo_id,),
            )
        )
        by_date: dict[str, list[dict[str, Any]]] = {}
        for row in observation_rows:
            by_date.setdefault(row["snapshot_date"], []).append(
                {"code": row["code"], "name": row["name"], "final_rank": row["final_rank"]}
            )
        periods = []
        for account in conn.execute(
            "SELECT * FROM accounts WHERE combo_id=? ORDER BY account_id", (combo_id,)
        ):
            positions = []
            nav_rows = list(
                conn.execute(
                    "SELECT * FROM nav_history WHERE account_id=? ORDER BY date",
                    (account["account_id"],),
                )
            )
            latest_nav = nav_rows[-1] if nav_rows else None
            for position in conn.execute(
                "SELECT * FROM positions WHERE account_id=? ORDER BY code", (account["account_id"],)
            ):
                close = self.market.close_on_or_before(position["code"], latest_nav["date"]) if latest_nav else None
                market_value = float(position["shares"]) * close if close is not None else None
                weight = (
                    market_value
                    / (float(latest_nav["nav"]) * float(account["initial_cash"]))
                    * 100
                    if market_value is not None and latest_nav and float(latest_nav["nav"]) > 0
                    else None
                )
                positions.append(
                    {
                        "code": position["code"],
                        "name": position["name"],
                        "shares": _finite(position["shares"]),
                        "price": _finite(close),
                        "market_value": _finite(market_value),
                        "weight_pct": _finite(weight),
                        "cost_basis": _finite(position["cost_basis"]),
                        "unrealized_pnl_pct": _finite((market_value / float(position["cost_basis"]) - 1) * 100)
                        if market_value is not None and float(position["cost_basis"]) > 0
                        else None,
                        "first_entry_date": position["first_entry_date"],
                        "status": position["status"],
                    }
                )
            rebalances = []
            for row in conn.execute(
                "SELECT * FROM rebalances WHERE account_id=? ORDER BY due_date DESC",
                (account["account_id"],),
            ):
                item = dict(row)
                for key in (
                    "target_codes_json", "sold_codes_json", "held_codes_json",
                    "bought_codes_json", "pending_sell_codes_json", "skipped_buy_codes_json",
                ):
                    item[key.replace("_json", "")] = json.loads(item.pop(key) or "[]")
                rebalances.append(item)
            trades = [dict(row) for row in conn.execute(
                "SELECT * FROM trades WHERE account_id=? ORDER BY trade_date DESC,id DESC",
                (account["account_id"],),
            )]
            periods.append(
                {
                    "account_id": account["account_id"],
                    "horizon_key": account["horizon_key"],
                    "horizon_label": HORIZON_BY_KEY[account["horizon_key"]]["label"],
                    "status": account["status"],
                    "initial_cash": _finite(account["initial_cash"]),
                    "inception_signal_date": account["inception_signal_date"],
                    "entry_exec_date": account["entry_exec_date"],
                    "actual_entry_date": account["actual_entry_date"],
                    "next_review_date": account["next_review_date"],
                    "metrics": self._account_metrics(conn, account),
                    "positions": positions,
                    "nav_history": [dict(row) for row in nav_rows],
                    "rebalances": rebalances,
                    "trades": trades,
                }
            )
        return {
            "combo_id": combo_id,
            "display_name": combo["display_name"],
            "expert_ids": expert_ids,
            "first_seen_date": combo["first_seen_date"],
            "last_seen_date": combo["last_seen_date"],
            "occurrence_count": combo["occurrence_count"],
            "observations": [
                {"snapshot_date": key, "stocks": value} for key, value in by_date.items()
            ],
            "periods": periods,
        }

    def _performance(self, conn: sqlite3.Connection, market_day: str) -> dict[str, Any]:
        start = "1900-01-01"
        benchmark = self.market.benchmark(start, market_day)
        cohorts = []
        dates = [
            row["snapshot_date"]
            for row in conn.execute(
                "SELECT DISTINCT snapshot_date FROM observations ORDER BY snapshot_date DESC"
            )
        ]
        for snapshot in dates:
            stocks = []
            for row in conn.execute(
                "SELECT o.*, h.history_start,h.history_end,h.bars,h.has_5y,h.cagr_1y_pct,"
                "h.cagr_3y_pct,h.cagr_5y_pct,h.total_return_5y_pct,h.max_drawdown_5y_pct,"
                "h.volatility_5y_pct,h.since_listing_cagr_pct,h.benchmark_cagr_5y_pct,"
                "h.excess_cagr_5y_pct,h.history_status "
                "FROM observations o LEFT JOIN stock_history_metrics h "
                "ON h.snapshot_date=o.snapshot_date AND h.code=o.code "
                "WHERE o.snapshot_date=? ORDER BY COALESCE(o.final_rank,999),o.code",
                (snapshot,),
            ):
                item = dict(row)
                item["expert_ids"] = json.loads(item.pop("expert_ids_json") or "[]")
                item["has_5y"] = bool(item.get("has_5y"))
                item["forward"] = compute_forward_metrics(
                    self.market.history(item["code"], start, market_day),
                    snapshot,
                    market_day,
                    benchmark,
                )
                stocks.append(item)
            available = [item for item in stocks if item.get("has_5y") and item.get("cagr_5y_pct") is not None]
            cagr_values = [float(item["cagr_5y_pct"]) for item in available]
            growth_values = [1 + float(item["total_return_5y_pct"]) / 100 for item in available]
            basket_cagr = None
            if growth_values:
                average_growth = float(np.mean(growth_values))
                if average_growth > 0:
                    basket_cagr = (average_growth ** (1 / 5) - 1) * 100
            cohorts.append(
                {
                    "snapshot_date": snapshot,
                    "stocks": stocks,
                    "summary": {
                        "stock_count": len(stocks),
                        "five_year_coverage": len(available),
                        "average_cagr_5y_pct": _finite(np.mean(cagr_values)) if cagr_values else None,
                        "median_cagr_5y_pct": _finite(np.median(cagr_values)) if cagr_values else None,
                        "equal_weight_basket_cagr_5y_pct": _finite(basket_cagr),
                    },
                }
            )
        return {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "market_date": market_day,
            "milestones": [
                {"key": f"{days}d", "trading_days": days, "label": label}
                for days, label in (
                    (5, "1周"), (20, "1个月"), (60, "3个月"), (120, "6个月"),
                    (250, "1年"), (750, "3年"), (1250, "5年"),
                )
            ],
            "cohorts": cohorts,
            "methodology": {
                "trailing": "截至入选日，按前复权总回报价格计算；历史不足五年不参与五年平均。",
                "average": "同时展示个股五年CAGR算术平均、中位数和完整五年股票的等权组合年化。",
                "forward": "以入选日后的首个有效开盘价起算；个股阶段表现不扣费，组合净值另行扣费。",
            },
        }

    def _write_csv(self, summary: dict[str, Any], performance: dict[str, Any], market_day: str) -> None:
        combo_rows = []
        for combo in summary["combos"]:
            for account in combo["accounts"]:
                combo_rows.append(
                    {
                        "market_date": market_day,
                        "screen_snapshot_date": summary["snapshot_date"],
                        "combo_id": combo["combo_id"],
                        "组合": combo["display_name"],
                        "专家人数": combo["expert_count"],
                        "首次出现": combo["first_seen_date"],
                        "累计出现次数": combo["occurrence_count"],
                        "复核周期": account["horizon_label"],
                        "状态": account["status"],
                        "实际建仓日": account.get("actual_entry_date"),
                        "下次复核日": account.get("next_review_date"),
                        "最新净值": account.get("nav"),
                        "累计收益_pct": account.get("cumulative_return_pct"),
                        "当日收益_pct": account.get("daily_return_pct"),
                        "年化收益_pct": account.get("annualized_return_pct"),
                        "最大回撤_pct": account.get("drawdown_pct"),
                        "基准累计_pct": account.get("benchmark_cumulative_pct"),
                        "超额收益_pct": account.get("excess_return_pct"),
                        "现金占比_pct": account.get("cash_weight_pct"),
                    }
                )
        save_csv(
            self.export_dir / f"模拟组合_{market_day}.csv",
            pd.DataFrame(combo_rows),
        )
        history_rows = []
        for cohort in performance["cohorts"]:
            for stock in cohort["stocks"]:
                forward = stock["forward"]
                history_rows.append(
                    {
                        "market_date": market_day,
                        "入选日": cohort["snapshot_date"],
                        "专家组合": stock["combo_id"],
                        "股票代码": stock["code"],
                        "股票名称": stock["name"],
                        "历史起点": stock.get("history_start"),
                        "历史终点": stock.get("history_end"),
                        "是否有完整五年": stock.get("has_5y"),
                        "一年年化_pct": stock.get("cagr_1y_pct"),
                        "三年年化_pct": stock.get("cagr_3y_pct"),
                        "五年年化_pct": stock.get("cagr_5y_pct"),
                        "五年累计_pct": stock.get("total_return_5y_pct"),
                        "五年最大回撤_pct": stock.get("max_drawdown_5y_pct"),
                        "五年波动率_pct": stock.get("volatility_5y_pct"),
                        "上市以来年化_pct": stock.get("since_listing_cagr_pct"),
                        "相对沪深300五年_pct": stock.get("excess_cagr_5y_pct"),
                        "历史状态": stock.get("history_status"),
                        "前向状态": forward.get("status"),
                        "入选后入场日": forward.get("entry_date"),
                        "入选后当前收益_pct": forward.get("current_return_pct"),
                        "入选后20日_pct": (forward.get("milestones") or {}).get("20d", {}).get("return_pct"),
                        "入选后250日_pct": (forward.get("milestones") or {}).get("250d", {}).get("return_pct"),
                    }
                )
        save_csv(
            self.export_dir / f"历史五年表现_{market_day}.csv",
            pd.DataFrame(history_rows),
        )
        detail = self._details_payload(summary)
        holding_rows = []
        nav_rows = []
        trade_rows = []
        for combo_id, item in detail.items():
            for period in item["periods"]:
                for position in period["positions"]:
                    holding_rows.append(
                        {
                            "market_date": market_day,
                            "combo_id": combo_id,
                            "组合": item["display_name"],
                            "复核周期": period["horizon_label"],
                            "股票代码": position["code"],
                            "股票名称": position["name"],
                            "持有份额": position["shares"],
                            "最新价": position["price"],
                            "市值": position["market_value"],
                            "权重_pct": position["weight_pct"],
                            "成本": position["cost_basis"],
                            "浮动盈亏_pct": position["unrealized_pnl_pct"],
                            "持有起始": position["first_entry_date"],
                            "状态": position["status"],
                        }
                    )
                for row in period["nav_history"]:
                    nav_rows.append(
                        {
                            "market_date": market_day,
                            "combo_id": combo_id,
                            "组合": item["display_name"],
                            "复核周期": period["horizon_label"],
                            **row,
                        }
                    )
                for trade in period["trades"]:
                    trade_rows.append(
                        {
                            "market_date": market_day,
                            "combo_id": combo_id,
                            "组合": item["display_name"],
                            "复核周期": period["horizon_label"],
                            **trade,
                        }
                    )
        save_csv(self.export_dir / f"模拟跟踪持仓_{market_day}.csv", pd.DataFrame(holding_rows))
        save_csv(self.export_dir / f"模拟跟踪净值_{market_day}.csv", pd.DataFrame(nav_rows))
        save_csv(self.export_dir / f"模拟跟踪交易_{market_day}.csv", pd.DataFrame(trade_rows))

    def _details_payload(self, summary: dict[str, Any]) -> dict[str, dict[str, Any]]:
        with self.session() as conn:
            return {
                combo["combo_id"]: self._detail(conn, combo["combo_id"])
                for combo in summary["combos"]
            }

    def export(self, snapshot: str, market_day: str | None = None) -> dict[str, Any]:
        market_day = _iso(market_day or snapshot)
        with self._lock, self.session() as conn:
            summary = self._summary(conn, snapshot, market_day)
            performance = self._performance(conn, market_day)
            details = {
                combo["combo_id"]: self._detail(conn, combo["combo_id"])
                for combo in summary["combos"]
            }
            detail_dir = self.export_dir / "tracking_details"
            detail_dir.mkdir(parents=True, exist_ok=True)
            for combo_id, detail in details.items():
                dump_json(detail_dir / f"{combo_id}.json", detail)
            dump_json(self.export_dir / "tracking_latest.json", summary)
            dump_json(self.export_dir / "tracking_performance_latest.json", performance)
            price_dir = self.export_dir / "tracking_prices"
            price_dir.mkdir(parents=True, exist_ok=True)
            codes = {
                row["code"]
                for row in conn.execute("SELECT DISTINCT code FROM observations")
            }
            for row in conn.execute("SELECT DISTINCT code FROM positions"):
                codes.add(row["code"])
            for code in codes:
                history = self.market.history(code, "1900-01-01", market_day)
                rows = history.tail(260).to_dict(orient="records")
                dump_json(price_dir / f"{code}.json", rows)
        self._write_csv(summary, performance, market_day)
        return summary


def run_tracking(
    dashboard: dict[str, Any] | None = None,
    market_date: str | None = None,
    engine: TrackingEngine | None = None,
) -> dict[str, Any]:
    if dashboard is None:
        dashboard = json.loads(
            (EXPORT_DIR / "latest_dashboard.json").read_text(encoding="utf-8")
        )
    engine = engine or TrackingEngine()
    return engine.sync(dashboard, market_date=market_date)
