from __future__ import annotations

import gzip
import json
import math
import os
import pickle
import threading
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .config import (
    APP_CONFIG,
    EXPERT_SPECS,
    EXPORT_DIR,
    SECOND_STAGE_WEIGHTS,
    STAGE_LABELS,
    STATUS_PATH,
)
from .providers import (
    DataSourceError,
    completed_trade_date,
    fetch_balance,
    fetch_cashflow,
    fetch_dividends,
    fetch_index_history,
    fetch_monthly_valuations,
    fetch_performance,
    fetch_price_history,
    fetch_sina_financial_snapshot,
    fetch_valuation_snapshot,
)
from .scoring import (
    build_metric_snapshot,
    combine_second_stage,
    make_comment,
    market_metrics,
    prepare_universe,
    score_experts,
    sentiment_metrics,
    technical_metrics,
)
from .storage import (
    EXPERT_TEMPLATE_COLUMNS,
    SECOND_STAGE_TEMPLATE_COLUMNS,
    append_event,
    default_status,
    dump_json,
    ensure_directories,
    ensure_templates,
    load_json,
    load_status,
    save_csv,
    save_status,
    update_source_health,
)


STAGE_ORDER = [
    "universe",
    "financials",
    "expert_screen",
    "cross_match",
    "technical_market_sentiment",
    "export_validate",
    "tracking",
]
STATE_CACHE_DIR = Path(__file__).resolve().parent.parent / "runtime" / "cache" / "state"
LOCK_PATH = Path(__file__).resolve().parent.parent / "runtime" / "pipeline.lock"


def latest_annual_year(target_date: str) -> int:
    target = pd.Timestamp(target_date)
    return target.year - 1 if target.month >= 5 else target.year - 2


def cross_validate_candidate(
    row: pd.Series,
    secondary: dict[str, Any],
    history: pd.DataFrame,
    target_date: str,
) -> dict[str, Any]:
    if not secondary:
        return {
            "validation_status": "数据不足",
            "validation_score": 0,
            "validation_source": "新浪财经财务指标未返回",
            "validation_details": "{}",
            "roe_source2": np.nan,
            "debt_ratio_source2": np.nan,
            "netmargin_source2": np.nan,
            "current_ratio_source2": np.nan,
            "ocf_to_profit_source2": np.nan,
            "close_source2": np.nan,
        }
    checks: dict[str, dict[str, Any]] = {}

    def compare(
        field: str,
        local_value: Any,
        remote_value: Any,
        tolerance_abs: float,
        tolerance_rel: float | None = None,
    ) -> None:
        try:
            local = float(local_value)
            remote = float(remote_value)
        except (TypeError, ValueError):
            return
        if not math.isfinite(local) or not math.isfinite(remote):
            return
        difference = abs(local - remote)
        relative = difference / max(abs(local), abs(remote), 1e-9)
        passed = difference <= tolerance_abs
        if tolerance_rel is not None:
            passed = passed or relative <= tolerance_rel
        checks[field] = {
            "local": round(local, 4),
            "secondary": round(remote, 4),
            "difference": round(difference, 4),
            "tolerance": tolerance_abs,
            "passed": bool(passed),
        }

    compare("ROE", row.get("roe_latest"), secondary.get("roe"), 6.0)
    compare(
        "资产负债率",
        row.get("debt_ratio"),
        secondary.get("debt_ratio"),
        1.0,
    )
    compare(
        "销售净利率",
        row.get("netmargin_latest"),
        secondary.get("netmargin"),
        1.0,
    )
    compare(
        "流动比率",
        row.get("current_ratio"),
        secondary.get("current_ratio"),
        0.15,
        0.08,
    )
    compare(
        "经营现金流/净利润",
        row.get("ocf_to_profit"),
        secondary.get("ocf_to_profit"),
        0.2,
        0.12,
    )

    close_secondary = np.nan
    if not history.empty and "date" in history.columns:
        point = history[history["date"].astype(str) == target_date]
        if not point.empty:
            close_secondary = float(
                pd.to_numeric(point.iloc[-1]["close"], errors="coerce")
            )
            compare("收盘价", row.get("close"), close_secondary, 0.01, 0.005)

    compared = len(checks)
    passed_count = sum(bool(item["passed"]) for item in checks.values())
    pass_ratio = passed_count / compared if compared else 0
    if compared >= 4 and passed_count == compared:
        status = "通过"
    elif compared >= 3 and pass_ratio >= 0.75:
        status = "部分通过"
    elif compared:
        status = "未通过"
    else:
        status = "数据不足"
    return {
        "validation_status": status,
        "validation_score": round(pass_ratio * 100, 2),
        "validation_source": "新浪财经财务指标 + 腾讯日线",
        "validation_details": json.dumps(checks, ensure_ascii=False),
        "roe_source2": secondary.get("roe"),
        "debt_ratio_source2": secondary.get("debt_ratio"),
        "netmargin_source2": secondary.get("netmargin"),
        "current_ratio_source2": secondary.get("current_ratio"),
        "ocf_to_profit_source2": secondary.get("ocf_to_profit"),
        "close_source2": (
            round(close_secondary, 4) if math.isfinite(close_secondary) else np.nan
        ),
    }


def _clean_value(value: Any) -> Any:
    if value is pd.NA:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        if math.isnan(float(value)) or math.isinf(float(value)):
            return None
        return round(float(value), 6)
    if isinstance(value, (np.bool_,)):
        return bool(value)
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    if isinstance(value, pd.Timestamp):
        return value.strftime("%Y-%m-%d")
    return value


def frame_records(frame: pd.DataFrame) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for raw in frame.to_dict(orient="records"):
        records.append({key: _clean_value(value) for key, value in raw.items()})
    return records


class PipelineRunner:
    def __init__(self) -> None:
        ensure_directories()
        ensure_templates()
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._cancel = threading.Event()
        self._queued: dict[str, Any] | None = None

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def start(
        self,
        stage: str = "all",
        mode: str = "manual",
        force: bool = False,
        target_date: str | None = None,
    ) -> dict[str, Any]:
        if stage not in {"all", *STAGE_ORDER}:
            raise ValueError(f"未知阶段: {stage}")
        with self._lock:
            if self.running:
                if not force:
                    return {
                        "accepted": False,
                        "message": "已有任务运行中；如需强制重启请使用重新刷新。",
                    }
                self._queued = {"stage": stage, "mode": mode, "target_date": target_date}
                self._cancel.set()
                return {
                    "accepted": True,
                    "message": "已请求停止当前任务，并将在当前步骤结束后从头重跑。",
                }
            if self._cross_process_locked():
                return {
                    "accepted": False,
                    "message": "计划任务或另一个工作台进程正在筛选，请稍后查看进度。",
                }
            self._thread = threading.Thread(
                target=self._run_thread,
                args=(stage, mode, target_date),
                name=f"stock-pipeline-{uuid.uuid4().hex[:8]}",
                daemon=True,
            )
            self._cancel.clear()
            self._thread.start()
            return {"accepted": True, "message": "筛选任务已启动。"}

    def _run_thread(
        self, stage: str, mode: str, target_date: str | None = None
    ) -> None:
        try:
            self.run(stage=stage, mode=mode, target_date=target_date)
        except Exception as exc:  # noqa: BLE001
            status = load_status()
            status["state"] = "failed"
            status["completed_at"] = datetime.now().isoformat(timespec="seconds")
            status["last_error"] = str(exc)
            status["message"] = f"运行失败：{exc}"
            current = status.get("current_stage")
            if current in status.get("stages", {}):
                status["stages"][current]["state"] = "failed"
                status["stages"][current]["message"] = str(exc)
            save_status(status)
            append_event(
                {
                    "run_id": status.get("run_id"),
                    "level": "error",
                    "stage": current,
                    "message": str(exc),
                    "trace": traceback.format_exc(limit=8),
                }
            )
        finally:
            with self._lock:
                queued = self._queued
                self._queued = None
            if queued and not self._cancel.is_set():
                self.start(
                    queued["stage"],
                    queued["mode"],
                    force=False,
                    target_date=queued.get("target_date"),
                )
            elif queued:
                self._cancel.clear()
                self.start(
                    queued["stage"],
                    queued["mode"],
                    force=False,
                    target_date=queued.get("target_date"),
                )

    def run(
        self,
        stage: str = "all",
        mode: str = "manual",
        target_date: str | None = None,
    ) -> None:
        handle = self._acquire_process_lock()
        if handle is None:
            raise DataSourceError("已有另一个筛选任务正在运行")
        try:
            self._run_locked(stage=stage, mode=mode, target_date=target_date)
        finally:
            self._release_process_lock(handle)

    def _run_locked(
        self,
        stage: str = "all",
        mode: str = "manual",
        target_date: str | None = None,
    ) -> None:
        target_date = target_date or completed_trade_date()
        run_id = f"{target_date.replace('-', '')}-{datetime.now():%H%M%S}-{uuid.uuid4().hex[:6]}"
        status = default_status()
        status.update(
            {
                "state": "running",
                "run_id": run_id,
                "mode": mode,
                "target_date": target_date,
                "started_at": datetime.now().isoformat(timespec="seconds"),
                "message": "正在启动筛选任务",
            }
        )
        save_status(status)
        append_event(
            {
                "run_id": run_id,
                "level": "info",
                "stage": "system",
                "message": f"启动任务，阶段={stage}，目标交易日={target_date}",
            }
        )

        start_index = 0 if stage == "all" else STAGE_ORDER.index(stage)
        state = self._load_state(target_date)
        if start_index > 0 and not self._has_prerequisite_state(state, start_index):
            start_index = 0
            status["message"] = "未找到所选阶段的前序缓存，已从主数据阶段重新执行"
            save_status(status)
        if not state:
            state = {}
        state["target_date"] = target_date
        state["latest_year"] = latest_annual_year(target_date)
        if start_index > 0:
            for prior_stage in STAGE_ORDER[:start_index]:
                status["stages"][prior_stage].update(
                    {
                        "state": "complete",
                        "message": "复用前序缓存",
                        "progress": 100,
                    }
                )
            if "universe" in state:
                status["counts"]["mainboard_universe"] = int(len(state["universe"]))
                status["counts"]["eligible_universe"] = int(
                    state["universe"]["eligible"].sum()
                )
            if "scored" in state:
                status["counts"]["expert_candidates"] = int(
                    sum(
                        state["scored"][f"top10_{expert.id}"].sum()
                        for expert in EXPERT_SPECS
                    )
                )
                status["counts"]["unique_expert_candidates"] = int(
                    (state["scored"]["expert_hits"] > 0).sum()
                )
                status["counts"]["consensus_candidates"] = int(
                    state["scored"]["consensus"].sum()
                )
            if "second_stage" in state:
                status["counts"]["second_stage_candidates"] = int(
                    len(state["second_stage"])
                )
                status["counts"]["final_pool"] = int(
                    state["second_stage"]["final_pool"].sum()
                )
                status["market_regime"] = state.get("market_regime", {})
            save_status(status)

        for idx in range(start_index, len(STAGE_ORDER)):
            if self._cancel.is_set():
                status["state"] = "cancelled"
                status["message"] = "任务已停止，等待新的刷新。"
                status["completed_at"] = datetime.now().isoformat(timespec="seconds")
                save_status(status)
                break
            stage_id = STAGE_ORDER[idx]
            self._begin_stage(status, stage_id, idx)
            try:
                if stage_id == "universe":
                    self._stage_universe(state, status)
                elif stage_id == "financials":
                    self._stage_financials(state, status)
                elif stage_id == "expert_screen":
                    self._stage_expert_screen(state, status)
                elif stage_id == "cross_match":
                    self._stage_cross_match(state, status)
                elif stage_id == "technical_market_sentiment":
                    self._stage_second_stage(state, status)
                elif stage_id == "export_validate":
                    self._stage_export_validate(state, status)
                elif stage_id == "tracking":
                    self._stage_tracking(status)
                self._save_state(target_date, state)
                self._complete_stage(status, stage_id, idx)
            except Exception:
                status["state"] = "failed"
                status["stages"][stage_id]["state"] = "failed"
                status["stages"][stage_id]["message"] = "阶段执行失败"
                save_status(status)
                raise

        if load_status().get("state") != "cancelled":
            status = load_status()
            status["state"] = "complete"
            status["percent"] = 100
            status["current_stage"] = None
            status["completed_at"] = datetime.now().isoformat(timespec="seconds")
            status["message"] = "本轮筛选与CSV落盘已完成"
            save_status(status)
            append_event(
                {
                    "run_id": run_id,
                    "level": "success",
                    "stage": "system",
                    "message": "任务完成",
                }
            )

    def _stage_tracking(self, status: dict[str, Any]) -> None:
        from .tracking import run_tracking

        target_date = status["target_date"]
        self._stage_progress(status, "tracking", 15, "读取自然生成的专家组并补齐长期行情")
        dashboard = load_json(EXPORT_DIR / "latest_dashboard.json", {}) or {}
        if not dashboard:
            raise DataSourceError("缺少最新筛选快照，无法启动模拟跟踪")
        if dashboard.get("snapshot_date") != target_date:
            raise DataSourceError(
                f"筛选快照日期 {dashboard.get('snapshot_date')} 与目标交易日 {target_date} 不一致"
            )
        self._stage_progress(status, "tracking", 35, "结算组合持仓与交易费用")
        summary = run_tracking(dashboard, market_date=target_date)
        status["counts"]["tracking_combos"] = int(summary["counts"]["observed_combos"])
        status["counts"]["tracking_accounts"] = int(summary["counts"]["accounts"])
        self._stage_progress(
            status,
            "tracking",
            100,
            f"已跟踪 {summary['counts']['observed_combos']} 个自然组合，"
            f"{summary['counts']['accounts']} 个周期账户",
        )

    def _state_path(self, target_date: str) -> Path:
        return STATE_CACHE_DIR / f"pipeline_{target_date}.pkl.gz"

    def _load_state(self, target_date: str) -> dict[str, Any]:
        path = self._state_path(target_date)
        if not path.exists():
            return {}
        try:
            with gzip.open(path, "rb") as handle:
                value = pickle.load(handle)
            return value if isinstance(value, dict) else {}
        except (OSError, pickle.PickleError, EOFError):
            return {}

    def _save_state(self, target_date: str, state: dict[str, Any]) -> None:
        path = self._state_path(target_date)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(f".tmp.{os.getpid()}.{threading.get_ident()}")
        with gzip.open(temp, "wb", compresslevel=5) as handle:
            pickle.dump(state, handle, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(temp, path)

    @staticmethod
    def _has_prerequisite_state(state: dict[str, Any], start_index: int) -> bool:
        required_by_stage = {
            "universe": [],
            "financials": ["universe"],
            "expert_screen": ["universe", "performance", "balances", "cashflows", "dividends", "monthly_valuations"],
            "cross_match": ["scored"],
            "technical_market_sentiment": ["scored"],
            "export_validate": ["scored", "second_stage"],
            "tracking": ["scored", "second_stage"],
        }
        stage_id = STAGE_ORDER[start_index]
        required = required_by_stage.get(stage_id, [])
        return all(key in state for key in required)

    @staticmethod
    def _acquire_process_lock():
        LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
        handle = LOCK_PATH.open("a+", encoding="utf-8")
        try:
            import msvcrt

            handle.seek(0)
            if not handle.read(1):
                handle.write("0")
                handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            handle.seek(0)
            handle.truncate()
            handle.write(
                f"{os.getpid()} {datetime.now().isoformat(timespec='seconds')}"
            )
            handle.flush()
            return handle
        except (OSError, ImportError):
            handle.close()
            return None

    @staticmethod
    def _release_process_lock(handle) -> None:
        try:
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        except (OSError, ImportError):
            pass
        finally:
            handle.close()

    @classmethod
    def _cross_process_locked(cls) -> bool:
        handle = cls._acquire_process_lock()
        if handle is None:
            return True
        cls._release_process_lock(handle)
        return False

    def _begin_stage(self, status: dict[str, Any], stage_id: str, idx: int) -> None:
        status["current_stage"] = stage_id
        status["message"] = STAGE_LABELS[stage_id]
        status["percent"] = round(idx / len(STAGE_ORDER) * 100)
        status["stages"][stage_id].update(
            {
                "state": "running",
                "message": "执行中",
                "started_at": datetime.now().isoformat(timespec="seconds"),
                "progress": 0,
            }
        )
        save_status(status)
        append_event(
            {
                "run_id": status["run_id"],
                "level": "info",
                "stage": stage_id,
                "message": f"开始：{STAGE_LABELS[stage_id]}",
            }
        )

    def _stage_progress(
        self,
        status: dict[str, Any],
        stage_id: str,
        progress: float,
        message: str,
    ) -> None:
        status["stages"][stage_id]["progress"] = round(max(0, min(progress, 100)))
        status["stages"][stage_id]["message"] = message
        status["message"] = message
        base = STAGE_ORDER.index(stage_id) / len(STAGE_ORDER) * 100
        status["percent"] = round(base + progress / len(STAGE_ORDER))
        save_status(status)

    def _complete_stage(self, status: dict[str, Any], stage_id: str, idx: int) -> None:
        status["stages"][stage_id].update(
            {
                "state": "complete",
                "message": "完成",
                "progress": 100,
                "completed_at": datetime.now().isoformat(timespec="seconds"),
            }
        )
        status["percent"] = round((idx + 1) / len(STAGE_ORDER) * 100)
        save_status(status)

    def _stage_universe(self, state: dict[str, Any], status: dict[str, Any]) -> None:
        target_date = state["target_date"]
        self._stage_progress(status, "universe", 8, "读取最近完整交易日估值快照")
        valuation = fetch_valuation_snapshot(target_date)
        if valuation.empty:
            raise DataSourceError(f"{target_date} 估值快照为空")
        universe = prepare_universe(valuation)
        if universe.empty:
            raise DataSourceError("沪深主板股票池为空")
        state["valuation"] = valuation
        state["universe"] = universe
        status["counts"]["mainboard_universe"] = int(len(universe))
        status["counts"]["eligible_universe"] = int(universe["eligible"].sum())
        self._stage_progress(
            status,
            "universe",
            100,
            f"主板 {len(universe)} 只，可评分 {int(universe['eligible'].sum())} 只",
        )
        update_source_health(
            [
                {
                    "id": "eastmoney_datacenter",
                    "state": "ok",
                    "last_success": datetime.now().isoformat(timespec="seconds"),
                    "rows": int(len(valuation)),
                    "target_date": target_date,
                }
            ]
        )

    def _stage_financials(self, state: dict[str, Any], status: dict[str, Any]) -> None:
        latest_year = state["latest_year"]
        target_date = state["target_date"]
        years = list(range(latest_year - 10, latest_year + 1))
        performance: dict[int, pd.DataFrame] = {}
        balances: dict[int, pd.DataFrame] = {}
        cashflows: dict[int, pd.DataFrame] = {}
        dividends: dict[int, pd.DataFrame] = {}
        total_calls = len(years) + 4 + 7 + 1
        done = 0

        for year in years:
            if self._cancel.is_set():
                return
            report_date = f"{year}-12-31"
            performance[year] = fetch_performance(report_date)
            done += 1
            self._stage_progress(
                status,
                "financials",
                done / total_calls * 70,
                f"读取 {year} 年业绩报表",
            )
        for year in range(latest_year - 1, latest_year + 1):
            report_date = f"{year}-12-31"
            balances[year] = fetch_balance(report_date)
            cashflows[year] = fetch_cashflow(report_date)
            done += 2
            self._stage_progress(
                status,
                "financials",
                done / total_calls * 88,
                f"读取 {year} 年资产负债表与现金流",
            )
        for year in range(latest_year - 6, latest_year + 1):
            report_date = f"{year}-12-31"
            dividends[year] = fetch_dividends(report_date)
            done += 1
            self._stage_progress(
                status,
                "financials",
                75 + (done / total_calls) * 10,
                f"读取 {year} 年分红记录",
            )
        self._stage_progress(status, "financials", 82, "读取近五年月末估值序列")
        monthly_start = (
            pd.Timestamp(target_date) - pd.DateOffset(years=5, months=1)
        ).strftime("%Y-%m-%d")
        monthly = fetch_monthly_valuations(
            monthly_start,
            target_date,
            progress=lambda current, total: self._stage_progress(
                status,
                "financials",
                82 + current / max(total, 1) * 17,
                f"五年估值历史 {current}/{total}",
            ),
        )
        state["performance"] = performance
        state["balances"] = balances
        state["cashflows"] = cashflows
        state["dividends"] = dividends
        state["monthly_valuations"] = monthly
        self._stage_progress(status, "financials", 100, "财务与估值数据准备完成")
        update_source_health(
            [
                {
                    "id": "eastmoney_value",
                    "state": "ok" if not monthly.empty else "degraded",
                    "last_success": datetime.now().isoformat(timespec="seconds"),
                    "rows": int(len(monthly)),
                    "target_date": target_date,
                }
            ]
        )

    def _stage_expert_screen(self, state: dict[str, Any], status: dict[str, Any]) -> None:
        self._stage_progress(status, "expert_screen", 10, "对齐财务、估值与股东回报指标")
        metrics = build_metric_snapshot(
            state["universe"],
            state["performance"],
            state["balances"],
            state["cashflows"],
            state["dividends"],
            state["monthly_valuations"],
            state["latest_year"],
        )
        self._stage_progress(status, "expert_screen", 55, "计算六位专家加权得分")
        scored, components = score_experts(metrics)
        state["metrics"] = metrics
        state["scored"] = scored
        state["components"] = components
        status["counts"]["expert_candidates"] = int(
            sum(scored[f"top10_{expert.id}"].sum() for expert in EXPERT_SPECS)
        )
        self._stage_progress(status, "expert_screen", 100, "六位专家Top10已生成")

    def _stage_cross_match(self, state: dict[str, Any], status: dict[str, Any]) -> None:
        self._stage_progress(status, "cross_match", 20, "统计专家命中次数")
        scored = state["scored"]
        top_columns = [f"top10_{expert.id}" for expert in EXPERT_SPECS]
        scored["expert_hits"] = scored[top_columns].sum(axis=1).astype(int)
        names: list[list[str]] = []
        for _, row in scored.iterrows():
            names.append(
                [
                    expert.short_name
                    for expert in EXPERT_SPECS
                    if bool(row.get(f"top10_{expert.id}", False))
                ]
            )
        scored["expert_names_list"] = names
        scored["expert_names"] = scored["expert_names_list"].map("、".join)
        scored["consensus"] = scored["expert_hits"] >= int(
            APP_CONFIG.get("consensus_min_experts", 2)
        )
        candidate_mask = scored["expert_hits"] > 0
        state["candidate_count"] = int(candidate_mask.sum())
        state["consensus_count"] = int(scored["consensus"].sum())
        status["counts"]["unique_expert_candidates"] = state["candidate_count"]
        status["counts"]["consensus_candidates"] = state["consensus_count"]
        self._stage_progress(
            status,
            "cross_match",
            100,
            f"候选 {state['candidate_count']} 只，专家交集 {state['consensus_count']} 只",
        )

    def _stage_second_stage(self, state: dict[str, Any], status: dict[str, Any]) -> None:
        scored = state["scored"]
        candidates = scored[scored["expert_hits"] > 0].copy()
        if candidates.empty:
            raise DataSourceError("专家Top10没有候选股票")
        target_date = state["target_date"]
        history_start = (
            pd.Timestamp(target_date) - pd.DateOffset(years=1, months=2)
        ).strftime("%Y-%m-%d")
        self._stage_progress(status, "technical_market_sentiment", 5, "读取沪深300与候选日K")
        try:
            index_history = fetch_index_history(history_start, target_date)
        except Exception:
            index_history = pd.DataFrame()

        histories: dict[str, pd.DataFrame] = {}
        codes = candidates["code"].tolist()
        with ThreadPoolExecutor(max_workers=6) as pool:
            future_map = {
                pool.submit(fetch_price_history, code, history_start, target_date): code
                for code in codes
            }
            completed = 0
            for future in as_completed(future_map):
                code = future_map[future]
                try:
                    histories[code] = future.result()
                except Exception:
                    histories[code] = pd.DataFrame()
                completed += 1
                self._stage_progress(
                    status,
                    "technical_market_sentiment",
                    5 + completed / max(len(codes), 1) * 55,
                    f"候选日K {completed}/{len(codes)}",
                )

        validations: dict[str, dict[str, Any]] = {}
        latest_year = int(state["latest_year"])
        with ThreadPoolExecutor(max_workers=6) as pool:
            future_map = {
                pool.submit(fetch_sina_financial_snapshot, code, latest_year): code
                for code in codes
            }
            completed = 0
            for future in as_completed(future_map):
                code = future_map[future]
                try:
                    validations[code] = future.result()
                except Exception:
                    validations[code] = {}
                completed += 1
                self._stage_progress(
                    status,
                    "technical_market_sentiment",
                    62 + completed / max(len(codes), 1) * 16,
                    f"二次数据源核验 {completed}/{len(codes)}",
                )

        industry_daily = scored.groupby("industry")["pct_change"].median()
        industry_pe_median = scored.groupby("industry")["pe_ttm"].median()
        records: list[dict[str, Any]] = []
        for _, row in candidates.iterrows():
            code = row["code"]
            history = histories.get(code, pd.DataFrame())
            technical = technical_metrics(history)
            industry_pct = float(industry_daily.get(row["industry"], np.nan))
            industry_pe = float(industry_pe_median.get(row["industry"], np.nan))
            if math.isfinite(industry_pe) and row["pe_ttm"] > 0:
                same_industry = scored.loc[
                    (scored["industry"] == row["industry"]) & (scored["pe_ttm"] > 0),
                    "pe_ttm",
                ]
                pe_sector_pct = (
                    float((same_industry <= row["pe_ttm"]).mean() * 100)
                    if not same_industry.empty
                    else 50.0
                )
            else:
                pe_sector_pct = np.nan
            market = market_metrics(
                technical,
                history,
                index_history,
                valuation_percentile=(
                    float(row["pe_pct5y"]) if math.isfinite(row["pe_pct5y"]) else 50.0
                ),
                industry_pct=industry_pct,
                industry_pe_percentile=pe_sector_pct,
            )
            sentiment = sentiment_metrics(technical, history)
            tech_score, market_score, sentiment_score, total_score = combine_second_stage(
                technical, market, sentiment
            )
            record = row.to_dict()
            record.update(technical)
            record.update(market)
            record.update(sentiment)
            validation = cross_validate_candidate(
                row,
                validations.get(code, {}),
                history,
                target_date,
            )
            record.update(validation)
            record.update(
                {
                    "technical_score": tech_score,
                    "market_score": market_score,
                    "sentiment_score": sentiment_score,
                    "second_stage_score": total_score,
                    "source_summary": "东方财富主源 + 新浪财务/腾讯日线二次核验 + MX MCP抽查",
                }
            )
            risk_flags = []
            if not bool(row["eligible"]):
                risk_flags.append(str(row["risk_flag"]))
            if technical.get("volatility20", 0) > 55:
                risk_flags.append("高波动")
            if technical.get("max_drawdown120", 0) < -35:
                risk_flags.append("中期回撤偏大")
            if not math.isfinite(float(row.get("fcf_conversion", np.nan))):
                risk_flags.append("现金流数据不完整")
            if validation["validation_status"] not in {"通过", "部分通过"}:
                risk_flags.append(f"二次核验{validation['validation_status']}")
            record["risk_flags"] = "、".join(risk_flags) if risk_flags else "未见硬性风险标签"
            record["comment"] = make_comment(
                pd.Series(record), list(row["expert_names_list"])
            )
            records.append(record)

        second = pd.DataFrame(records)
        second = second.sort_values(
            ["expert_hits", "second_stage_score"], ascending=[False, False]
        ).reset_index(drop=True)
        valid_pool = second["validation_status"].isin({"通过", "部分通过"})
        consensus = second[second["consensus"] & valid_pool].sort_values(
            ["expert_hits", "second_stage_score"], ascending=[False, False]
        )
        pool_size = int(APP_CONFIG.get("final_pool_size", 6))
        selected = list(consensus.head(pool_size).index)
        if len(selected) < pool_size:
            remaining = second[
                valid_pool & ~second.index.isin(selected)
            ].sort_values("second_stage_score", ascending=False)
            selected.extend(remaining.head(pool_size - len(selected)).index.tolist())
        second["final_pool"] = second.index.isin(selected)
        second["final_rank"] = pd.Series(pd.NA, index=second.index, dtype="Int64")
        selected_frame = second.loc[selected].copy()
        if "consensus" in selected_frame.columns:
            selected_frame = selected_frame.sort_values(
                ["consensus", "expert_hits", "second_stage_score"],
                ascending=[False, False, False],
            )
        else:
            selected_frame = selected_frame.sort_values(
                "second_stage_score", ascending=False
            )
        for rank, idx in enumerate(selected_frame.index, start=1):
            second.at[idx, "final_rank"] = rank
        state["second_stage"] = second
        state["histories"] = histories
        state["index_history"] = index_history
        status["counts"]["second_stage_candidates"] = int(len(second))
        status["counts"]["final_pool"] = int(second["final_pool"].sum())
        status["counts"]["validation_passed"] = int(
            second["validation_status"].isin({"通过", "部分通过"}).sum()
        )
        market_regime = self._market_regime_summary(index_history, scored)
        state["market_regime"] = market_regime
        status["market_regime"] = market_regime
        self._stage_progress(
            status,
            "technical_market_sentiment",
            100,
            f"技术、市场、情绪评分完成，最终池 {int(second['final_pool'].sum())} 只",
        )
        update_source_health(
            [
                {
                    "id": "tencent_quotes",
                    "state": "ok" if histories else "degraded",
                    "last_success": datetime.now().isoformat(timespec="seconds"),
                    "rows": int(sum(len(item) for item in histories.values())),
                    "target_date": target_date,
                },
                {
                    "id": "sina_quotes",
                    "state": "ok",
                    "last_success": datetime.now().isoformat(timespec="seconds"),
                    "rows": len(fetch_trade_date_count()),
                    "target_date": target_date,
                },
                {
                    "id": "sina_financial_validation",
                    "state": "ok" if validations else "degraded",
                    "last_success": datetime.now().isoformat(timespec="seconds"),
                    "rows": len(validations),
                    "target_date": target_date,
                },
            ]
        )

    def _market_regime_summary(
        self, index_history: pd.DataFrame, scored: pd.DataFrame
    ) -> dict[str, Any]:
        if index_history.empty:
            return {"label": "数据不足", "score": None, "breadth": None}
        close = pd.to_numeric(index_history["close"], errors="coerce").dropna()
        latest = float(close.iloc[-1])
        ma60 = float(close.tail(60).mean())
        ma120 = float(close.tail(120).mean())
        breadth = float((scored["pct_change"] > 0).mean() * 100)
        score = (
            50
            + (latest / ma60 - 1) * 300
            + (latest / ma120 - 1) * 150
            + (breadth - 50) * 0.5
        )
        score = max(0.0, min(100.0, score))
        label = "偏强" if score >= 60 else "震荡" if score >= 40 else "偏弱"
        return {
            "label": label,
            "score": round(score, 1),
            "breadth": round(breadth, 1),
            "csi300": round(latest, 2),
            "csi300_ma60": round(ma60, 2),
            "csi300_ma120": round(ma120, 2),
        }

    def _stage_export_validate(self, state: dict[str, Any], status: dict[str, Any]) -> None:
        self._stage_progress(status, "export_validate", 10, "生成专家筛选CSV")
        target_date = state["target_date"]
        scored = state["scored"].copy()
        scored["snapshot_date"] = target_date
        scored["trade_date"] = target_date
        scored["source_summary"] = (
            "东方财富数据中心; 腾讯行情; 新浪交易日历; MX MCP字段抽查"
        )
        expert_export = self._expert_export_frame(scored)
        expert_path = EXPORT_DIR / f"专家筛选_{target_date}.csv"
        save_csv(expert_path, expert_export)

        self._stage_progress(status, "export_validate", 45, "生成二阶段评分CSV")
        second = state["second_stage"].copy()
        second["snapshot_date"] = target_date
        second["trade_date"] = target_date
        second_export = self._second_stage_export_frame(second)
        second_path = EXPORT_DIR / f"二阶段评分_{target_date}.csv"
        save_csv(second_path, second_export)

        self._stage_progress(status, "export_validate", 75, "生成工作台展示数据")
        price_dir = EXPORT_DIR / "prices" / target_date
        price_dir.mkdir(parents=True, exist_ok=True)
        for code, frame in state["histories"].items():
            if not frame.empty:
                dump_json(
                    price_dir / f"{code}.json",
                    frame_records(frame.tail(260)),
                )
        dashboard = self._build_dashboard(state, expert_path, second_path)
        dump_json(EXPORT_DIR / f"dashboard_{target_date}.json", dashboard)
        dump_json(EXPORT_DIR / "latest_dashboard.json", dashboard)

        if len(expert_export) < 100:
            raise DataSourceError("专家筛选CSV记录数异常")
        if second_export.empty:
            raise DataSourceError("二阶段CSV为空")
        if int(second["final_pool"].sum()) == 0:
            raise DataSourceError("最终推荐池为空")
        status["counts"]["expert_csv_rows"] = int(len(expert_export))
        status["counts"]["second_stage_csv_rows"] = int(len(second_export))
        status["csv_files"] = [str(expert_path), str(second_path)]
        self._stage_progress(status, "export_validate", 100, "CSV与仪表盘数据校验通过")

    def _expert_export_frame(self, scored: pd.DataFrame) -> pd.DataFrame:
        frame = scored.copy()
        for expert in EXPERT_SPECS:
            frame[f"score_{expert.id}"] = frame[f"score_{expert.id}"].round(2)
        columns = [column for column in EXPERT_TEMPLATE_COLUMNS if column in frame.columns]
        return frame[columns].sort_values(
            ["top10_munger", "top10_davis", "top10_fisher", "top10_lynch", "top10_graham", "top10_neff"],
            ascending=False,
        )

    def _second_stage_export_frame(self, second: pd.DataFrame) -> pd.DataFrame:
        frame = second.copy()
        numeric_columns = [
            column
            for column in SECOND_STAGE_TEMPLATE_COLUMNS
            if column in frame.columns
            and column
            not in {
                "snapshot_date",
                "trade_date",
                "code",
                "name",
                "industry",
                "expert_names",
                "comment",
                "risk_flags",
                "source_summary",
                "validation_status",
                "validation_source",
                "validation_details",
            }
        ]
        for column in numeric_columns:
            frame[column] = pd.to_numeric(frame[column], errors="coerce").round(4)
        columns = [column for column in SECOND_STAGE_TEMPLATE_COLUMNS if column in frame.columns]
        return frame[columns]

    def _build_dashboard(
        self,
        state: dict[str, Any],
        expert_path: Path,
        second_path: Path,
    ) -> dict[str, Any]:
        scored = state["scored"]
        second = state["second_stage"]
        target_date = state["target_date"]
        expert_payload: dict[str, Any] = {}
        for expert in EXPERT_SPECS:
            top = scored[scored[f"top10_{expert.id}"]].sort_values(
                f"score_{expert.id}", ascending=False
            )
            expert_payload[expert.id] = {
                "id": expert.id,
                "name": expert.name,
                "short_name": expert.short_name,
                "thesis": expert.thesis,
                "weights": expert.weights,
                "top10": frame_records(top),
                "leader": (
                    {
                        "code": top.iloc[0]["code"],
                        "name": top.iloc[0]["name"],
                        "score": round(float(top.iloc[0][f"score_{expert.id}"]), 2),
                    }
                    if not top.empty
                    else None
                ),
            }
        final_rows = second[second["final_pool"]].sort_values("final_rank")
        finalists = frame_records(final_rows)
        all_second = frame_records(second)
        overlap_matrix = []
        for left in EXPERT_SPECS:
            row = {"expert": left.short_name}
            left_codes = set(
                scored.loc[scored[f"top10_{left.id}"], "code"].astype(str)
            )
            for right in EXPERT_SPECS:
                right_codes = set(
                    scored.loc[scored[f"top10_{right.id}"], "code"].astype(str)
                )
                row[right.short_name] = len(left_codes & right_codes)
            overlap_matrix.append(row)
        return {
            "snapshot_date": target_date,
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "market_regime": state.get("market_regime", {}),
            "counts": {
                "mainboard_universe": int(len(scored)),
                "eligible_universe": int(scored["eligible"].sum()),
                "expert_records": int(
                    sum(scored[f"top10_{expert.id}"].sum() for expert in EXPERT_SPECS)
                ),
                "unique_expert_candidates": int((scored["expert_hits"] > 0).sum()),
                "consensus_candidates": int(scored["consensus"].sum()),
                "final_pool": int(len(final_rows)),
            },
            "experts": expert_payload,
            "overlap_matrix": overlap_matrix,
            "final_pool": finalists,
            "second_stage": all_second,
            "files": {
                "expert_csv": str(expert_path),
                "second_stage_csv": str(second_path),
            },
            "source_summary": "MCP字段抽查 + 东方财富结构化数据 + 腾讯行情 + 新浪交易日历",
            "disclaimer": "本工作台仅用于个人研究和筛选记录，不构成投资建议。",
        }


def fetch_trade_date_count() -> pd.DataFrame:
    from .providers import fetch_trade_calendar

    calendar = fetch_trade_calendar()
    return pd.DataFrame({"trade_date": calendar.strftime("%Y-%m-%d")})

