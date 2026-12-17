from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "app_config.json"
SOURCE_CATALOG_PATH = ROOT / "config" / "source_catalog.json"
DATA_DIR = ROOT / "data"
EXPORT_DIR = DATA_DIR / "exports"
TEMPLATE_DIR = DATA_DIR / "templates"
CACHE_DIR = ROOT / "runtime" / "cache"
PRICE_DIR = CACHE_DIR / "prices"
RUNTIME_DIR = ROOT / "runtime"
STATUS_PATH = RUNTIME_DIR / "status.json"
EVENTS_PATH = RUNTIME_DIR / "run_events.jsonl"
SOURCE_HEALTH_PATH = DATA_DIR / "source_health.json"
STATIC_DIR = ROOT / "static"


def load_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return default


APP_CONFIG = load_json(CONFIG_PATH, {})


@dataclass(frozen=True)
class ExpertSpec:
    id: str
    name: str
    short_name: str
    thesis: str
    weights: dict[str, float]
    exempt_financial_metrics: frozenset[str] = frozenset()


EXPERT_SPECS: tuple[ExpertSpec, ...] = (
    ExpertSpec(
        id="munger",
        name="查理·芒格",
        short_name="芒格",
        thesis="高质量生意、长期高资本回报、现金产出与低杠杆。",
        weights={
            "roic_proxy": 20,
            "roe3_avg": 15,
            "fcf_conversion": 15,
            "debt_ratio": 10,
            "capex_intensity": 5,
            "eps_cagr_10y": 10,
            "pe_ttm": 15,
            "total_mv": 10,
        },
        exempt_financial_metrics=frozenset(
            {"fcf_conversion", "capex_intensity"}
        ),
    ),
    ExpertSpec(
        id="davis",
        name="戴维斯双击",
        short_name="戴维斯",
        thesis="盈利增长与低估值重估的乘法效应，辅以质量和股东回报。",
        weights={
            "eps_yoy": 20,
            "pe_pct5y": 20,
            "pe_ttm": 15,
            "netprofit_yoy": 10,
            "roe_latest": 10,
            "fcf_conversion": 10,
            "payout_5y_min": 10,
            "eps_cagr_3y": 5,
        },
        exempt_financial_metrics=frozenset({"fcf_conversion"}),
    ),
    ExpertSpec(
        id="fisher",
        name="菲利普·费雪",
        short_name="费雪",
        thesis="长期成长潜力、研发与利润率质量，并以估值护栏控制价格。",
        weights={
            "revenue_cagr_3y": 15,
            "revenue_yoy": 10,
            "eps_yoy": 10,
            "eps_cagr_10y": 10,
            "roe3_avg": 10,
            "netmargin_3y_min": 10,
            "peg": 10,
            "fcf_conversion": 10,
            "total_mv": 5,
            "gross_margin_stability": 10,
        },
        exempt_financial_metrics=frozenset({"fcf_conversion"}),
    ),
    ExpertSpec(
        id="lynch",
        name="彼得·林奇",
        short_name="林奇",
        thesis="以PEG和可理解增长为核心，强调负债、存货与现金质量。",
        weights={
            "peg": 20,
            "pe_ttm": 10,
            "eps_yoy": 15,
            "revenue_cagr_3y": 10,
            "sales_inventory_spread": 15,
            "roe3_avg": 10,
            "fcf_conversion": 10,
            "total_mv": 5,
            "debt_ratio": 5,
        },
        exempt_financial_metrics=frozenset(
            {"fcf_conversion", "sales_inventory_spread"}
        ),
    ),
    ExpertSpec(
        id="graham",
        name="本杰明·格雷厄姆",
        short_name="格雷厄姆",
        thesis="估值、资产负债表安全、长期盈利稳定与股东回报。",
        weights={
            "graham_number": 15,
            "pe_avg3y": 10,
            "pb": 10,
            "current_ratio": 10,
            "positive_earnings_10y": 10,
            "profit_quality_3y": 10,
            "dividend_years_7y": 10,
            "solvency_proxy": 10,
            "total_mv": 5,
            "eps_growth_10y": 10,
        },
        exempt_financial_metrics=frozenset({"current_ratio"}),
    ),
    ExpertSpec(
        id="neff",
        name="约翰·聂夫",
        short_name="聂夫",
        thesis="相对低估值、7%-20%的温和增长、股息与TRR回报比。",
        weights={
            "trr_rel_market": 20,
            "pe_ttm": 15,
            "eps_yoy": 15,
            "dividend_yield": 10,
            "roe3_avg": 10,
            "total_mv": 5,
            "fcf_conversion": 10,
            "dividend_years_5y": 5,
            "relative_pe_discount": 10,
        },
        exempt_financial_metrics=frozenset({"fcf_conversion"}),
    ),
)


EXPERT_BY_ID = {item.id: item for item in EXPERT_SPECS}

STAGE_LABELS = {
    "universe": "主板股票池",
    "financials": "财务与估值",
    "expert_screen": "六专家评分",
    "cross_match": "交集分析",
    "technical_market_sentiment": "双源核验与综合打分",
    "export_validate": "落盘校验",
    "tracking": "模拟跟踪",
}

SECOND_STAGE_WEIGHTS = APP_CONFIG.get(
    "second_stage_weights",
    {"technical": 0.4, "market": 0.35, "sentiment": 0.25},
)

