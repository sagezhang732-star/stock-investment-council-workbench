from __future__ import annotations

import csv
import json
import os
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

import pandas as pd

from .config import (
    CACHE_DIR,
    EVENTS_PATH,
    EXPORT_DIR,
    PRICE_DIR,
    RUNTIME_DIR,
    SOURCE_HEALTH_PATH,
    STATUS_PATH,
    TEMPLATE_DIR,
)


_WRITE_LOCK = threading.RLock()


def ensure_directories() -> None:
    for path in (
        CACHE_DIR,
        EXPORT_DIR,
        TEMPLATE_DIR,
        PRICE_DIR,
        RUNTIME_DIR,
    ):
        path.mkdir(parents=True, exist_ok=True)


def atomic_write_text(path: Path, text: str, encoding: str = "utf-8") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f"{path.name}.tmp.{os.getpid()}.{threading.get_ident()}")
    with _WRITE_LOCK:
        temp.write_text(text, encoding=encoding)
        for attempt in range(20):
            try:
                os.replace(temp, path)
                break
            except PermissionError:
                if attempt == 19:
                    try:
                        temp.unlink(missing_ok=True)
                    except OSError:
                        pass
                    raise
                time.sleep(0.05 * (attempt + 1))


def dump_json(path: Path, payload: Any) -> None:
    atomic_write_text(
        path,
        json.dumps(payload, ensure_ascii=False, indent=2, default=str),
    )


def load_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return default


def save_csv(path: Path, frame: pd.DataFrame, encoding: str = "utf-8-sig") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f"{path.name}.tmp.{os.getpid()}.{threading.get_ident()}")
    with _WRITE_LOCK:
        frame.to_csv(temp, index=False, encoding=encoding, quoting=csv.QUOTE_MINIMAL)
        os.replace(temp, path)


def save_cached_csv(path: Path, frame: pd.DataFrame) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f"{path.name}.tmp.{os.getpid()}.{threading.get_ident()}")
    with _WRITE_LOCK:
        frame.to_csv(temp, index=False, encoding="utf-8")
        os.replace(temp, path)


def read_cached_csv(path: Path) -> pd.DataFrame | None:
    if not path.exists():
        return None
    try:
        return pd.read_csv(path, dtype={"code": "string", "SECURITY_CODE": "string"})
    except (pd.errors.EmptyDataError, OSError):
        return None


def default_status() -> dict[str, Any]:
    return {
        "state": "idle",
        "run_id": None,
        "mode": None,
        "target_date": None,
        "started_at": None,
        "completed_at": None,
        "current_stage": None,
        "percent": 0,
        "message": "等待首次运行",
        "stages": {
            key: {
                "state": "pending",
                "message": "等待",
                "started_at": None,
                "completed_at": None,
                "progress": 0,
            }
            for key in (
                "universe",
                "financials",
                "expert_screen",
                "cross_match",
                "technical_market_sentiment",
                "export_validate",
                "tracking",
            )
        },
        "counts": {},
        "last_error": None,
    }


def load_status() -> dict[str, Any]:
    return load_json(STATUS_PATH, default_status())


def save_status(status: dict[str, Any]) -> None:
    dump_json(STATUS_PATH, status)


def append_event(event: dict[str, Any]) -> None:
    EVENTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    event = {"timestamp": datetime.now().isoformat(timespec="seconds"), **event}
    with _WRITE_LOCK:
        with EVENTS_PATH.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, ensure_ascii=False) + "\n")


def update_source_health(entries: Iterable[dict[str, Any]]) -> None:
    current = load_json(SOURCE_HEALTH_PATH, {"updated_at": None, "sources": []})
    index = {item["id"]: item for item in current.get("sources", [])}
    for entry in entries:
        index[entry["id"]] = entry
    dump_json(
        SOURCE_HEALTH_PATH,
        {
            "updated_at": datetime.now().isoformat(timespec="seconds"),
            "sources": sorted(index.values(), key=lambda item: item["id"]),
        },
    )


EXPERT_TEMPLATE_COLUMNS = [
    "snapshot_date",
    "trade_date",
    "code",
    "name",
    "exchange",
    "board",
    "industry",
    "industry_code",
    "risk_flag",
    "eligible",
    "total_mv",
    "pe_ttm",
    "pe_pct5y",
    "pe_pct_basis",
    "pe_history_months",
    "pb",
    "eps_yoy",
    "netprofit_yoy",
    "revenue_yoy",
    "eps_cagr_3y",
    "eps_cagr_10y",
    "revenue_cagr_3y",
    "roe_latest",
    "roe3_avg",
    "netmargin_3y_min",
    "netmargin_latest",
    "gross_margin_stability",
    "roic_proxy",
    "fcf_conversion",
    "ocf_to_profit",
    "capex_intensity",
    "debt_ratio",
    "current_ratio",
    "solvency_proxy",
    "peg",
    "graham_number",
    "dividend_yield",
    "payout_5y_min",
    "dividend_years_5y",
    "dividend_years_7y",
    "trr",
    "trr_rel_market",
    "relative_pe_discount",
    "data_coverage",
    "score_munger",
    "rank_munger",
    "top10_munger",
    "score_davis",
    "rank_davis",
    "top10_davis",
    "score_fisher",
    "rank_fisher",
    "top10_fisher",
    "score_lynch",
    "rank_lynch",
    "top10_lynch",
    "score_graham",
    "rank_graham",
    "top10_graham",
    "score_neff",
    "rank_neff",
    "top10_neff",
    "source_summary",
]

SECOND_STAGE_TEMPLATE_COLUMNS = [
    "snapshot_date",
    "trade_date",
    "code",
    "name",
    "industry",
    "expert_hits",
    "expert_names",
    "consensus",
    "final_pool",
    "final_rank",
    "technical_score",
    "market_score",
    "sentiment_score",
    "second_stage_score",
    "trend_score",
    "relative_strength_score",
    "momentum_score",
    "volume_price_score",
    "risk_score",
    "breakout_score",
    "liquidity_score",
    "market_regime_score",
    "industry_score",
    "relative_valuation_score",
    "beta_score",
    "turnover_score",
    "volume_anomaly_score",
    "sentiment_heat_score",
    "limit_strength_score",
    "close",
    "ret20",
    "ret60",
    "relative_ret20",
    "volatility20",
    "max_drawdown120",
    "turnover20_proxy",
    "pe_ttm",
    "pb",
    "total_mv",
    "validation_status",
    "validation_score",
    "validation_source",
    "validation_details",
    "roe_source2",
    "debt_ratio_source2",
    "netmargin_source2",
    "current_ratio_source2",
    "ocf_to_profit_source2",
    "close_source2",
    "comment",
    "risk_flags",
    "source_summary",
]


def ensure_templates() -> None:
    expert_path = TEMPLATE_DIR / "专家筛选模板.csv"
    second_path = TEMPLATE_DIR / "二阶段筛选模板.csv"
    expert_header = []
    second_header = []
    if expert_path.exists():
        try:
            expert_header = pd.read_csv(expert_path, nrows=0).columns.tolist()
        except (pd.errors.EmptyDataError, OSError):
            expert_header = []
    if second_path.exists():
        try:
            second_header = pd.read_csv(second_path, nrows=0).columns.tolist()
        except (pd.errors.EmptyDataError, OSError):
            second_header = []
    if expert_header != EXPERT_TEMPLATE_COLUMNS:
        save_csv(expert_path, pd.DataFrame(columns=EXPERT_TEMPLATE_COLUMNS))
    if second_header != SECOND_STAGE_TEMPLATE_COLUMNS:
        save_csv(second_path, pd.DataFrame(columns=SECOND_STAGE_TEMPLATE_COLUMNS))


def list_exports() -> list[dict[str, Any]]:
    ensure_directories()
    rows: list[dict[str, Any]] = []
    for path in sorted(EXPORT_DIR.glob("*.csv"), reverse=True):
        rows.append(
            {
                "name": path.name,
                "path": str(path),
                "size": path.stat().st_size,
                "updated_at": datetime.fromtimestamp(path.stat().st_mtime).isoformat(
                    timespec="seconds"
                ),
            }
        )
    return rows

