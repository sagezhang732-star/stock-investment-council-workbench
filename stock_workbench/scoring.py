from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Callable

import numpy as np
import pandas as pd

from .config import EXPERT_BY_ID, EXPERT_SPECS, ExpertSpec


FINANCIAL_INDUSTRIES = ("银行", "保险", "证券", "多元金融")


@dataclass(frozen=True)
class DirectionSpec:
    direction: str
    target: float
    scale: float
    upper: float | None = None


DEFAULT_DIRECTIONS: dict[str, DirectionSpec] = {
    "roic_proxy": DirectionSpec("higher", 15, 8),
    "roe3_avg": DirectionSpec("higher", 12, 6),
    "roe_latest": DirectionSpec("higher", 12, 6),
    "fcf_conversion": DirectionSpec("higher", 0.6, 0.45),
    "debt_ratio": DirectionSpec("lower", 70, 15),
    "capex_intensity": DirectionSpec("lower", 15, 12),
    "eps_cagr_10y": DirectionSpec("higher", 8, 7),
    "pe_ttm": DirectionSpec("lower", 25, 9),
    "total_mv": DirectionSpec("higher_log", math.log10(100e8), 1.0),
    "eps_yoy": DirectionSpec("higher", 15, 12),
    "pe_pct5y": DirectionSpec("lower", 30, 20),
    "netprofit_yoy": DirectionSpec("higher", 10, 12),
    "payout_5y_min": DirectionSpec("higher", 30, 20),
    "eps_cagr_3y": DirectionSpec("higher", 12, 10),
    "revenue_cagr_3y": DirectionSpec("higher", 8, 8),
    "revenue_yoy": DirectionSpec("higher", 15, 12),
    "netmargin_3y_min": DirectionSpec("higher", 8, 6),
    "peg": DirectionSpec("lower", 1.5, 0.7),
    "gross_margin_stability": DirectionSpec("higher", 0.7, 0.25),
    "sales_inventory_spread": DirectionSpec("higher", 0, 10),
    "graham_number": DirectionSpec("lower", 22.5, 10),
    "pe_avg3y": DirectionSpec("lower", 15, 6),
    "pb": DirectionSpec("lower", 1.5, 1.0),
    "current_ratio": DirectionSpec("higher", 2.0, 1.0),
    "positive_earnings_10y": DirectionSpec("higher", 10, 3),
    "profit_quality_3y": DirectionSpec("higher", 3, 1.2),
    "dividend_years_7y": DirectionSpec("higher", 7, 2.5),
    "solvency_proxy": DirectionSpec("higher", 1.0, 0.8),
    "eps_growth_10y": DirectionSpec("higher", 33, 35),
    "trr_rel_market": DirectionSpec("higher", 1.5, 0.6),
    "dividend_yield": DirectionSpec("higher", 3, 2),
    "dividend_years_5y": DirectionSpec("higher", 5, 1.8),
    "relative_pe_discount": DirectionSpec("higher", 0.2, 0.25),
}


def _numeric(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce").replace([np.inf, -np.inf], np.nan)


def _safe_div(numerator: pd.Series, denominator: pd.Series) -> pd.Series:
    result = numerator / denominator.replace(0, np.nan)
    return result.replace([np.inf, -np.inf], np.nan)


def cagr(current: pd.Series, base: pd.Series, years: int) -> pd.Series:
    valid = (base > 0) & (current > 0)
    result = pd.Series(np.nan, index=current.index, dtype=float)
    result.loc[valid] = ((current.loc[valid] / base.loc[valid]) ** (1 / years) - 1) * 100
    return result


def _board(code: str) -> tuple[str, str] | None:
    code = str(code).zfill(6)
    if code[:3] in {"600", "601", "603", "605"}:
        return "SH", "沪市主板"
    if code[:3] in {"000", "001", "002", "003"}:
        return "SZ", "深市主板"
    return None


def clean_display_name(name: Any) -> str:
    text = str(name or "").strip()
    for prefix in ("XD", "XR", "DR"):
        if text.startswith(prefix) and len(text) > len(prefix):
            return text[len(prefix) :]
    return text


def prepare_universe(valuation: pd.DataFrame) -> pd.DataFrame:
    if valuation.empty:
        return pd.DataFrame()
    frame = valuation.copy()
    frame["code"] = frame["SECURITY_CODE"].astype(str).str.zfill(6)
    boards = frame["code"].map(_board)
    frame["exchange"] = boards.map(lambda item: item[0] if item else None)
    frame["board"] = boards.map(lambda item: item[1] if item else None)
    frame = frame[frame["board"].notna()].copy()
    frame["raw_name"] = frame["SECURITY_NAME_ABBR"].fillna("").astype(str)
    frame["name"] = frame["raw_name"].map(clean_display_name)
    frame["industry"] = frame.get("BOARD_NAME", pd.Series(index=frame.index)).fillna(
        "未分类"
    )
    frame["industry_code"] = frame.get("BOARD_CODE", pd.Series(index=frame.index)).fillna(
        ""
    )
    frame["close"] = _numeric(frame["CLOSE_PRICE"])
    frame["pct_change"] = _numeric(frame["CHANGE_RATE"])
    frame["total_mv"] = _numeric(frame["TOTAL_MARKET_CAP"])
    frame["circ_mv"] = _numeric(frame.get("NOTLIMITED_MARKETCAP_A", np.nan))
    frame["total_shares"] = _numeric(frame.get("TOTAL_SHARES", np.nan))
    frame["free_shares"] = _numeric(frame.get("FREE_SHARES_A", np.nan))
    frame["pe_ttm"] = _numeric(frame.get("PE_TTM", np.nan))
    frame["pe_lyr"] = _numeric(frame.get("PE_LAR", np.nan))
    frame["pb"] = _numeric(frame.get("PB_MRQ", np.nan))
    frame["ps_ttm"] = _numeric(frame.get("PS_TTM", np.nan))
    frame["pcf_ttm"] = _numeric(frame.get("PCF_OCF_TTM", np.nan))
    risk = pd.Series("正常", index=frame.index, dtype=object)
    risk.loc[frame["raw_name"].str.startswith(("ST", "*ST"))] = "风险警示"
    risk.loc[(frame["close"].isna()) | (frame["close"] <= 0)] = "停牌或行情缺失"
    frame["risk_flag"] = risk
    frame["eligible"] = frame["risk_flag"].eq("正常")
    return frame.reset_index(drop=True)


def _year_frame(
    mapping: dict[int, pd.DataFrame],
    year: int,
    columns: list[str],
) -> pd.DataFrame:
    frame = mapping.get(year)
    if frame is None or frame.empty:
        return pd.DataFrame(columns=["code", *columns])
    result = frame.copy()
    result["code"] = result["SECURITY_CODE"].astype(str).str.zfill(6)
    keep = ["code"] + [column for column in columns if column in result.columns]
    return result[keep].drop_duplicates("code", keep="last")


def _aggregate_dividends(frame: pd.DataFrame) -> pd.DataFrame:
    if frame.empty:
        return pd.DataFrame(
            columns=["code", "cash_per_share", "dividend_yield_pct", "payout_pct"]
        )
    data = frame.copy()
    data["code"] = data["SECURITY_CODE"].astype(str).str.zfill(6)
    data["cash_per_10"] = _numeric(data.get("PRETAX_BONUS_RMB", np.nan)).fillna(0)
    data["yield_pct"] = _numeric(data.get("DIVIDENT_RATIO", np.nan)).fillna(0) * 100
    data["eps"] = _numeric(data.get("BASIC_EPS", np.nan))
    grouped = (
        data.groupby("code", as_index=False)
        .agg(
            cash_per_10=("cash_per_10", "sum"),
            dividend_yield_pct=("yield_pct", "sum"),
            eps=("eps", "max"),
        )
        .reset_index(drop=True)
    )
    grouped["cash_per_share"] = grouped["cash_per_10"] / 10
    grouped["payout_pct"] = np.where(
        grouped["eps"] > 0,
        grouped["cash_per_share"] / grouped["eps"] * 100,
        np.nan,
    )
    return grouped[
        ["code", "cash_per_share", "dividend_yield_pct", "payout_pct"]
    ]


def build_metric_snapshot(
    universe: pd.DataFrame,
    annual_performance: dict[int, pd.DataFrame],
    balances: dict[int, pd.DataFrame],
    cashflows: dict[int, pd.DataFrame],
    dividends: dict[int, pd.DataFrame],
    monthly_valuations: pd.DataFrame,
    latest_year: int,
) -> pd.DataFrame:
    base = universe.copy()
    years = list(range(latest_year - 10, latest_year + 1))

    perf_by_year: dict[int, pd.DataFrame] = {}
    for year in years:
        perf = _year_frame(
            annual_performance,
            year,
            ["BASIC_EPS", "TOTAL_OPERATE_INCOME", "PARENT_NETPROFIT", "WEIGHTAVG_ROE", "XSMLL"],
        )
        perf_by_year[year] = perf

    def merge_year(
        target: pd.DataFrame,
        frame: pd.DataFrame,
        columns: list[str],
        suffix: str,
    ) -> pd.DataFrame:
        if frame.empty:
            for column in columns:
                target[f"{column}_{suffix}"] = np.nan
            return target
        renamed = frame.rename(columns={column: f"{column}_{suffix}" for column in columns})
        return target.merge(renamed, on="code", how="left")

    metrics = base.copy()
    for year in years:
        metrics = merge_year(
            metrics,
            perf_by_year[year],
            ["BASIC_EPS", "TOTAL_OPERATE_INCOME", "PARENT_NETPROFIT", "WEIGHTAVG_ROE", "XSMLL"],
            str(year),
        )

    balance_periods = list(range(latest_year - 2, latest_year + 1))
    latest_balance = _year_frame(
        balances,
        latest_year,
        [
            "TOTAL_ASSETS",
            "TOTAL_LIABILITIES",
            "TOTAL_EQUITY",
            "MONETARYFUNDS",
            "INVENTORY",
            "INVENTORY_RATIO",
            "CURRENT_RATIO",
            "DEBT_ASSET_RATIO",
        ],
    )
    latest_cash = _year_frame(
        cashflows,
        latest_year,
        ["NETCASH_OPERATE", "CONSTRUCT_LONG_ASSET"],
    )
    metrics = metrics.merge(latest_balance, on="code", how="left")
    metrics = metrics.merge(latest_cash, on="code", how="left")

    for column in [
        "TOTAL_ASSETS",
        "TOTAL_LIABILITIES",
        "TOTAL_EQUITY",
        "MONETARYFUNDS",
        "INVENTORY",
        "INVENTORY_RATIO",
        "CURRENT_RATIO",
        "DEBT_ASSET_RATIO",
        "NETCASH_OPERATE",
        "CONSTRUCT_LONG_ASSET",
    ]:
        metrics[column] = _numeric(metrics.get(column, np.nan))

    current_eps = _numeric(metrics.get(f"BASIC_EPS_{latest_year}", np.nan))
    previous_eps = _numeric(metrics.get(f"BASIC_EPS_{latest_year - 1}", np.nan))
    base_eps_3y = _numeric(metrics.get(f"BASIC_EPS_{latest_year - 3}", np.nan))
    base_eps_10y = _numeric(metrics.get(f"BASIC_EPS_{latest_year - 10}", np.nan))
    current_revenue = _numeric(
        metrics.get(f"TOTAL_OPERATE_INCOME_{latest_year}", np.nan)
    )
    base_revenue_3y = _numeric(
        metrics.get(f"TOTAL_OPERATE_INCOME_{latest_year - 3}", np.nan)
    )
    current_profit = _numeric(metrics.get(f"PARENT_NETPROFIT_{latest_year}", np.nan))

    metrics["eps_yoy"] = _safe_div(current_eps - previous_eps, previous_eps.abs()) * 100
    metrics["eps_cagr_3y"] = cagr(current_eps, base_eps_3y, 3)
    metrics["eps_cagr_10y"] = cagr(current_eps, base_eps_10y, 10)
    metrics["eps_growth_10y"] = (
        _safe_div(current_eps - base_eps_10y, base_eps_10y.abs()) * 100
    )
    metrics["revenue_cagr_3y"] = cagr(current_revenue, base_revenue_3y, 3)

    latest_growth = _year_frame(
        annual_performance,
        latest_year,
        ["YSTZ", "SJLTZ"],
    )
    metrics = metrics.merge(latest_growth, on="code", how="left")
    metrics["revenue_yoy"] = _numeric(metrics.get("YSTZ", np.nan))
    metrics["netprofit_yoy"] = _numeric(metrics.get("SJLTZ", np.nan))

    roe_columns = [f"WEIGHTAVG_ROE_{year}" for year in range(latest_year - 2, latest_year + 1)]
    metrics["roe_latest"] = _numeric(
        metrics.get(f"WEIGHTAVG_ROE_{latest_year}", np.nan)
    )
    metrics["roe3_avg"] = metrics[roe_columns].apply(pd.to_numeric, errors="coerce").mean(
        axis=1, skipna=True
    )

    margins: list[pd.Series] = []
    gross_margins: list[pd.Series] = []
    positive_profit_years: list[pd.Series] = []
    for year in range(latest_year - 9, latest_year + 1):
        revenue = _numeric(metrics.get(f"TOTAL_OPERATE_INCOME_{year}", np.nan))
        profit = _numeric(metrics.get(f"PARENT_NETPROFIT_{year}", np.nan))
        margins.append(_safe_div(profit, revenue) * 100)
        positive_profit_years.append(profit.gt(0))
    for year in range(latest_year - 2, latest_year + 1):
        gross_margins.append(_numeric(metrics.get(f"XSMLL_{year}", np.nan)))

    margin_frame = pd.concat(margins, axis=1)
    metrics["netmargin_latest"] = _safe_div(current_profit, current_revenue) * 100
    metrics["netmargin_3y_min"] = margin_frame.iloc[:, -3:].min(axis=1)
    metrics["positive_earnings_10y"] = (
        pd.concat(positive_profit_years, axis=1).sum(axis=1)
    )
    roe_frame = metrics[roe_columns].apply(pd.to_numeric, errors="coerce")
    metrics["profit_quality_3y"] = (
        roe_frame.gt(0).sum(axis=1) + margin_frame.iloc[:, -3:].gt(0).sum(axis=1)
    ) / 2
    gross_frame = pd.concat(gross_margins, axis=1)
    gross_std = gross_frame.std(axis=1, skipna=True)
    metrics["gross_margin_stability"] = 1 / (1 + gross_std.fillna(np.inf))

    invested_capital = metrics["TOTAL_ASSETS"] - metrics["MONETARYFUNDS"]
    metrics["roic_proxy"] = _safe_div(
        _numeric(metrics.get(f"PARENT_NETPROFIT_{latest_year}", np.nan)),
        invested_capital,
    ) * 100
    metrics["fcf_conversion"] = _safe_div(
        metrics["NETCASH_OPERATE"] - metrics["CONSTRUCT_LONG_ASSET"],
        _numeric(metrics.get(f"PARENT_NETPROFIT_{latest_year}", np.nan)),
    )
    metrics["ocf_to_profit"] = _safe_div(
        metrics["NETCASH_OPERATE"],
        _numeric(metrics.get(f"PARENT_NETPROFIT_{latest_year}", np.nan)),
    )
    metrics["capex_intensity"] = _safe_div(
        metrics["CONSTRUCT_LONG_ASSET"],
        _numeric(metrics.get(f"TOTAL_OPERATE_INCOME_{latest_year}", np.nan)),
    ) * 100
    metrics["debt_ratio"] = metrics["DEBT_ASSET_RATIO"]
    metrics["current_ratio"] = metrics["CURRENT_RATIO"] / 100
    metrics["solvency_proxy"] = _safe_div(
        metrics["TOTAL_EQUITY"], metrics["TOTAL_LIABILITIES"]
    )
    metrics["sales_inventory_spread"] = metrics["revenue_yoy"] - metrics["INVENTORY_RATIO"]

    payout_rows: list[pd.DataFrame] = []
    dividend_yearly: list[pd.DataFrame] = []
    for year, frame in dividends.items():
        agg = _aggregate_dividends(frame)
        if agg.empty:
            continue
        agg = agg.rename(
            columns={
                "cash_per_share": f"cash_div_{year}",
                "dividend_yield_pct": f"div_yield_{year}",
                "payout_pct": f"payout_{year}",
            }
        )
        payout_rows.append(agg.copy())
        cash_flags = agg[["code"]].copy()
        cash_flags["has_cash"] = agg[f"cash_div_{year}"] > 0
        dividend_yearly.append(
            cash_flags.rename(columns={"has_cash": f"has_cash_{year}"})
        )
    for frame in payout_rows + dividend_yearly:
        metrics = metrics.merge(frame, on="code", how="left")

    for year in range(latest_year - 6, latest_year + 1):
        metrics[f"div_yield_{year}"] = _numeric(metrics.get(f"div_yield_{year}", 0)).fillna(0)
        metrics[f"payout_{year}"] = _numeric(metrics.get(f"payout_{year}", np.nan))
        metrics[f"has_cash_{year}"] = metrics.get(f"has_cash_{year}", False).fillna(False)

    metrics["dividend_yield"] = metrics.get(
        f"div_yield_{latest_year}", pd.Series(0.0, index=metrics.index)
    )
    payout_5y_columns = [f"payout_{year}" for year in range(latest_year - 4, latest_year + 1)]
    for year in range(latest_year - 4, latest_year + 1):
        metrics[f"payout_{year}"] = _numeric(metrics.get(f"payout_{year}", 0)).fillna(0)
    metrics["payout_5y_min"] = metrics[payout_5y_columns].min(axis=1, skipna=True)
    metrics["dividend_years_5y"] = (
        metrics[
            [f"has_cash_{year}" for year in range(latest_year - 4, latest_year + 1)]
        ]
        .fillna(False)
        .sum(axis=1)
    )
    metrics["dividend_years_7y"] = (
        metrics[
            [f"has_cash_{year}" for year in range(latest_year - 6, latest_year + 1)]
        ]
        .fillna(False)
        .sum(axis=1)
    )

    metrics["peg"] = _safe_div(metrics["pe_ttm"], metrics["eps_cagr_3y"].where(
        metrics["eps_cagr_3y"] > 0
    ))
    metrics["graham_number"] = metrics["pe_ttm"] * metrics["pb"]
    metrics["trr"] = _safe_div(metrics["eps_yoy"] + metrics["dividend_yield"], metrics["pe_ttm"])
    market_trr = metrics.loc[metrics["eligible"], "trr"].median()
    metrics["trr_rel_market"] = _safe_div(
        metrics["trr"],
        pd.Series(market_trr, index=metrics.index),
    )
    industry_pe = metrics.groupby("industry")["pe_ttm"].transform("median")
    metrics["relative_pe_discount"] = 1 - _safe_div(metrics["pe_ttm"], industry_pe)

    metrics = _attach_valuation_history(metrics, monthly_valuations)
    metrics = metrics.replace([np.inf, -np.inf], np.nan)
    return metrics


def _attach_valuation_history(
    metrics: pd.DataFrame, monthly_valuations: pd.DataFrame
) -> pd.DataFrame:
    if monthly_valuations.empty:
        metrics["pe_pct5y"] = np.nan
        metrics["pe_avg3y"] = np.nan
        metrics["pe_history_months"] = np.nan
        metrics["pe_pct_basis"] = "数据不足"
        return metrics
    history = monthly_valuations.copy()
    history["code"] = history["SECURITY_CODE"].astype(str).str.zfill(6)
    history["pe"] = _numeric(history.get("PE_TTM", np.nan))
    history["trade_date"] = pd.to_datetime(history.get("TRADE_DATE", history.get("snapshot_date")))
    history = history[history["pe"] > 0].sort_values(["code", "trade_date"])
    current = metrics.set_index("code")["pe_ttm"]
    pct_values: dict[str, float] = {}
    avg3_values: dict[str, float] = {}
    history_months: dict[str, int] = {}
    pct_basis: dict[str, str] = {}
    for code, group in history.groupby("code", sort=False):
        current_pe = current.get(code, np.nan)
        if not math.isfinite(float(current_pe)) or current_pe <= 0:
            continue
        values = group["pe"].dropna().to_numpy()
        history_months[code] = int(len(values))
        if len(values) >= 3:
            pct_values[code] = float((values <= current_pe).mean() * 100)
            if len(values) >= 48:
                pct_basis[code] = "近五年"
            elif len(values) >= 24:
                pct_basis[code] = "近两年"
            elif len(values) >= 12:
                pct_basis[code] = "近一年"
            else:
                pct_basis[code] = "上市以来"
        recent = group[group["trade_date"] >= group["trade_date"].max() - pd.DateOffset(years=3)]
        if len(recent) >= 6:
            avg3_values[code] = float(recent["pe"].mean())
    metrics["pe_pct5y"] = metrics["code"].map(pct_values)
    metrics["pe_avg3y"] = metrics["code"].map(avg3_values)
    metrics["pe_history_months"] = metrics["code"].map(history_months)
    metrics["pe_pct_basis"] = metrics["code"].map(pct_basis).fillna("数据不足")
    return metrics


def _is_financial(industry: str) -> bool:
    text = str(industry or "")
    return any(token in text for token in FINANCIAL_INDUSTRIES)


def _direction_for(expert_id: str, metric: str) -> DirectionSpec:
    spec = DEFAULT_DIRECTIONS.get(metric)
    if spec is None:
        raise KeyError(f"未配置指标方向: {metric}")
    if expert_id == "lynch" and metric == "eps_yoy":
        return DirectionSpec("range", 24, 8, upper=40)
    if expert_id == "neff" and metric == "eps_yoy":
        return DirectionSpec("range", 13.5, 3.25, upper=20)
    if expert_id == "fisher" and metric == "peg":
        return DirectionSpec("lower", 2.0, 0.8)
    if expert_id == "lynch" and metric == "peg":
        return DirectionSpec("lower", 1.5, 0.6)
    if expert_id == "davis" and metric == "pe_ttm":
        return DirectionSpec("lower", 20, 8)
    if expert_id == "neff" and metric == "pe_ttm":
        return DirectionSpec("lower", 15, 7)
    return spec


def _percentile_score(series: pd.Series, higher_better: bool) -> pd.Series:
    numeric = _numeric(series)
    rank = numeric.rank(pct=True, method="average")
    return (rank if higher_better else 1 - rank) * 100


def _absolute_score(series: pd.Series, spec: DirectionSpec) -> pd.Series:
    values = _numeric(series)
    if spec.direction == "higher":
        return 65 + 35 * np.tanh((values - spec.target) / max(spec.scale, 1e-9))
    if spec.direction == "lower":
        return 65 + 35 * np.tanh((spec.target - values) / max(spec.scale, 1e-9))
    if spec.direction == "higher_log":
        logs = np.log10(values.where(values > 0))
        return 65 + 35 * np.tanh((logs - spec.target) / max(spec.scale, 1e-9))
    if spec.direction == "range":
        upper = spec.upper if spec.upper is not None else spec.target + spec.scale
        in_range = values.between(0, upper)
        distance = (values - spec.target).abs()
        score = 96 - (distance / max(spec.scale, 1e-9)) * 28
        return score.where(values >= 0, 15)
    raise ValueError(spec.direction)


def component_score(
    expert_id: str,
    metric: str,
    series: pd.Series,
) -> pd.Series:
    spec = _direction_for(expert_id, metric)
    absolute = _absolute_score(series, spec).clip(0, 100)
    higher_better = spec.direction in {"higher", "higher_log"}
    pct = _percentile_score(series, higher_better=higher_better)
    return (absolute * 0.68 + pct * 0.32).clip(0, 100)


def score_experts(metrics: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    scored = metrics.copy()
    component_tables: dict[str, pd.DataFrame] = {}

    for expert in EXPERT_SPECS:
        component_data: dict[str, pd.Series] = {}
        weighted = pd.Series(0.0, index=scored.index)
        available_weight = pd.Series(0.0, index=scored.index)
        is_financial = scored["industry"].map(_is_financial)
        total_weight = sum(expert.weights.values())

        for metric, weight in expert.weights.items():
            component = component_score(expert.id, metric, scored[metric])
            exempt = is_financial & (metric in expert.exempt_financial_metrics)
            effective = pd.Series(float(weight), index=scored.index).where(~exempt, 0.0)
            component = component.where(~exempt, 50.0)
            component_data[f"{expert.id}_{metric}_score"] = component
            available = component.notna() & ~exempt
            weighted += component.fillna(0) * effective
            available_weight += effective.where(available, 0)

        coverage = available_weight / total_weight
        score = weighted / available_weight.replace(0, np.nan)
        score = (score * (0.82 + 0.18 * coverage)).clip(0, 100)
        score = score.where(coverage >= 0.55)
        scored[f"coverage_{expert.id}"] = coverage
        scored[f"score_{expert.id}"] = score
        component_tables[expert.id] = pd.DataFrame(component_data, index=scored.index)

    scored["data_coverage"] = scored[
        [f"coverage_{expert.id}" for expert in EXPERT_SPECS]
    ].mean(axis=1)

    for expert in EXPERT_SPECS:
        score_column = f"score_{expert.id}"
        rank_column = f"rank_{expert.id}"
        top_column = f"top10_{expert.id}"
        scored[rank_column] = pd.Series(pd.NA, index=scored.index, dtype="Int64")
        eligible = scored["eligible"] & scored[score_column].notna()
        ranking = scored.loc[eligible, score_column].sort_values(ascending=False)
        selected = ranking.head(10).index
        for rank, (idx, _) in enumerate(ranking.items(), start=1):
            scored.at[idx, rank_column] = rank
        scored[top_column] = scored.index.isin(selected)

    return scored, component_tables


def _pct_return(values: pd.Series, periods: int) -> float:
    clean = pd.to_numeric(values, errors="coerce").dropna()
    if len(clean) <= periods or clean.iloc[-periods - 1] <= 0:
        return np.nan
    return float((clean.iloc[-1] / clean.iloc[-periods - 1] - 1) * 100)


def _score_linear(value: float, bad: float, good: float) -> float:
    if not math.isfinite(value):
        return np.nan
    if bad == good:
        return 50.0
    return float(np.clip((value - bad) / (good - bad) * 100, 0, 100))


def technical_metrics(history: pd.DataFrame) -> dict[str, float]:
    if history.empty or len(history) < 65:
        return {}
    frame = history.copy()
    for column in ("open", "close", "high", "low", "amount"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame = frame.dropna(subset=["close"]).reset_index(drop=True)
    close = frame["close"]
    latest = close.iloc[-1]
    ma20 = close.tail(20).mean()
    ma60 = close.tail(60).mean()
    ma120 = close.tail(120).mean() if len(close) >= 120 else ma60
    trend_points = sum(latest > value for value in (ma20, ma60, ma120))
    trend_slope = ma20 / close.tail(40).head(20).mean() - 1 if len(close) >= 40 else 0
    trend_score = trend_points / 3 * 80 + _score_linear(trend_slope, -0.08, 0.12) * 0.2

    ret20 = _pct_return(close, 20)
    ret60 = _pct_return(close, 60)
    amt = frame["amount"]
    vol5 = amt.tail(5).mean()
    vol20 = amt.tail(20).mean()
    volume_ratio = vol5 / vol20 if vol20 and math.isfinite(vol20) else np.nan
    momentum_score = (
        _score_linear(ret20, -12, 18) * 0.55
        + _score_linear(ret60, -20, 35) * 0.45
    )
    volume_price_score = _score_linear(volume_ratio, 0.55, 1.8)

    returns = close.pct_change().dropna()
    volatility20 = returns.tail(20).std() * math.sqrt(252) * 100
    risk_score = 100 - _score_linear(volatility20, 18, 75)
    running_max = close.tail(120).cummax()
    drawdown = (close.tail(120) / running_max - 1).min() * 100
    risk_score = risk_score * 0.6 + _score_linear(drawdown, -45, -5) * 0.4

    high60 = close.tail(60).max()
    low60 = close.tail(60).min()
    position60 = (latest - low60) / (high60 - low60) if high60 > low60 else 0.5
    breakout_score = _score_linear(position60, 0.25, 0.95)
    liquidity_score = _score_linear(math.log10(max(vol20, 1)), 4, 7)

    return {
        "close": latest,
        "ret20": ret20,
        "ret60": ret60,
        "volatility20": volatility20,
        "max_drawdown120": drawdown,
        "volume_ratio_5_20": volume_ratio,
        "turnover20_proxy": np.nan,
        "trend_score": trend_score,
        "momentum_score": momentum_score,
        "volume_price_score": volume_price_score,
        "risk_score": risk_score,
        "breakout_score": breakout_score,
        "liquidity_score": liquidity_score,
    }


def market_metrics(
    stock_technical: dict[str, float],
    stock_history: pd.DataFrame,
    index_history: pd.DataFrame,
    valuation_percentile: float,
    industry_pct: float,
    industry_pe_percentile: float,
) -> dict[str, float]:
    if stock_history.empty or index_history.empty:
        return {}
    stock = stock_history[["date", "close"]].copy()
    index = index_history[["date", "close"]].copy()
    stock["date"] = pd.to_datetime(stock["date"])
    index["date"] = pd.to_datetime(index["date"])
    stock["close"] = pd.to_numeric(stock["close"], errors="coerce")
    index["close"] = pd.to_numeric(index["close"], errors="coerce")
    merged = stock.merge(index, on="date", suffixes=("_stock", "_index")).dropna()
    if len(merged) < 65:
        return {}
    stock_ret20 = _pct_return(merged["close_stock"], 20)
    index_ret20 = _pct_return(merged["close_index"], 20)
    stock_ret60 = _pct_return(merged["close_stock"], 60)
    index_ret60 = _pct_return(merged["close_index"], 60)
    relative_ret20 = stock_ret20 - index_ret20
    relative_ret60 = stock_ret60 - index_ret60

    stock_returns = merged["close_stock"].pct_change()
    index_returns = merged["close_index"].pct_change()
    covariance = stock_returns.tail(120).cov(index_returns.tail(120))
    variance = index_returns.tail(120).var()
    beta = covariance / variance if variance and math.isfinite(variance) else np.nan

    index_close = merged["close_index"]
    ma60 = index_close.tail(60).mean()
    ma120 = index_close.tail(120).mean()
    latest_index = index_close.iloc[-1]
    market_regime_score = (
        _score_linear(latest_index / ma60 - 1, -0.1, 0.08) * 0.55
        + _score_linear(latest_index / ma120 - 1, -0.12, 0.12) * 0.45
    )
    rs_score = _score_linear(relative_ret20, -10, 12) * 0.55 + _score_linear(
        relative_ret60, -18, 22
    ) * 0.45
    industry_score = _score_linear(industry_pct, -3, 3)
    relative_valuation_score = 100 - _score_linear(industry_pe_percentile, 20, 90)
    beta_score = 100 - _score_linear(beta, 0.75, 1.65)
    turnover_score = _score_linear(valuation_percentile, 15, 90)
    return {
        "relative_ret20": relative_ret20,
        "relative_ret60": relative_ret60,
        "beta": beta,
        "relative_valuation_pct": industry_pe_percentile,
        "market_regime_score": market_regime_score,
        "relative_strength_score": rs_score,
        "industry_score": industry_score,
        "relative_valuation_score": relative_valuation_score,
        "beta_score": beta_score,
        "turnover_score": turnover_score,
    }


def sentiment_metrics(
    stock_technical: dict[str, float],
    history: pd.DataFrame,
) -> dict[str, float]:
    if history.empty:
        return {}
    frame = history.copy()
    frame["close"] = pd.to_numeric(frame["close"], errors="coerce")
    frame["amount"] = pd.to_numeric(frame["amount"], errors="coerce")
    close = frame["close"].dropna()
    returns = close.pct_change().dropna()
    limit_days = int((returns.tail(20) >= 0.095).sum())
    ret5 = _pct_return(close, 5)
    high250 = close.tail(250).max()
    low250 = close.tail(250).min()
    position250 = (
        (close.iloc[-1] - low250) / (high250 - low250) if high250 > low250 else 0.5
    )
    volume_anomaly = stock_technical.get("volume_ratio_5_20", np.nan)
    heat = _score_linear(ret5, -8, 10) * 0.45 + _score_linear(position250, 0.15, 0.95) * 0.55
    limit_strength = min(limit_days / 3 * 100, 100)
    close_strength = _score_linear(
        (close.iloc[-1] - frame["low"].iloc[-1])
        / max(frame["high"].iloc[-1] - frame["low"].iloc[-1], 1e-9),
        0.2,
        0.9,
    )
    return {
        "ret5": ret5,
        "position250": position250,
        "limit_days20": limit_days,
        "volume_anomaly_score": _score_linear(volume_anomaly, 0.55, 1.9),
        "sentiment_heat_score": heat,
        "limit_strength_score": limit_strength * 0.65 + close_strength * 0.35,
    }


def combine_second_stage(
    technical: dict[str, float],
    market: dict[str, float],
    sentiment: dict[str, float],
) -> tuple[float, float, float, float]:
    technical_weights = {
        "trend_score": 25,
        "relative_strength_score": 20,
        "momentum_score": 10,
        "volume_price_score": 10,
        "risk_score": 15,
        "breakout_score": 10,
        "liquidity_score": 10,
    }
    market_weights = {
        "relative_strength_score": 20,
        "industry_score": 15,
        "market_regime_score": 15,
        "relative_valuation_score": 15,
        "beta_score": 10,
        "turnover_score": 10,
    }
    sentiment_weights = {
        "volume_anomaly_score": 35,
        "sentiment_heat_score": 35,
        "limit_strength_score": 30,
    }

    def weighted(data: dict[str, float], weights: dict[str, float]) -> float:
        pairs = [
            (data[key], weight)
            for key, weight in weights.items()
            if key in data and math.isfinite(float(data[key]))
        ]
        if not pairs:
            return np.nan
        total = sum(weight for _, weight in pairs)
        return sum(value * weight for value, weight in pairs) / total

    tech_score = weighted({**technical, **market}, technical_weights)
    market_score = weighted({**technical, **market}, market_weights)
    sentiment_score = weighted(sentiment, sentiment_weights)
    second_score = (
        tech_score * 0.4 + market_score * 0.35 + sentiment_score * 0.25
    )
    return tech_score, market_score, sentiment_score, second_score


def make_comment(row: pd.Series, experts: list[str]) -> str:
    expert_text = "、".join(experts[:3]) if experts else "二阶段量化模型"
    strengths: list[str] = []
    if row.get("roe3_avg", np.nan) >= 12:
        strengths.append("三年ROE保持较高水平")
    if row.get("fcf_conversion", np.nan) >= 0.6:
        strengths.append("利润现金含量较好")
    if row.get("pe_pct5y", np.nan) <= 40:
        strengths.append("估值处于自身五年较低区间")
    if row.get("eps_yoy", np.nan) >= 10:
        strengths.append("盈利仍处扩张阶段")
    if not strengths:
        strengths.append("基本面与市场表现相对均衡")
    second = row.get("second_stage_score", 0)
    if second >= 68:
        tone = "技术、市场与情绪已经形成较明显的正向共振"
    elif second >= 50:
        tone = "技术、市场与情绪有所分化，但仍有部分指标形成支撑"
    else:
        tone = "技术或市场层面仍有压力，当前更适合作为观察对象"
    risk = row.get("risk_flags") or "暂未触发硬性风险标签"
    if str(risk).startswith("未见") or str(risk).startswith("暂未"):
        follow_up = "估值、经营现金流与净利率的边际变化"
    else:
        follow_up = f"{risk}，并继续核对经营现金流与净利率"
    return (
        f"该股由{expert_text}框架共同关注，核心优势是{'，'.join(strengths[:2])}。"
        f"中长期逻辑取决于盈利质量能否延续，以及当前估值是否仍有足够的安全边际。"
        f"当前{tone}；后续重点跟踪{follow_up}。"
    )

