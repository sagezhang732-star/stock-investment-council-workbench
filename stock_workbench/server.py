from __future__ import annotations

import json
import mimetypes
import sys
import threading
import time
from datetime import datetime
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

from .config import (
    DATA_DIR,
    EXPORT_DIR,
    ROOT,
    SOURCE_CATALOG_PATH,
    SOURCE_HEALTH_PATH,
    STATIC_DIR,
    STATUS_PATH,
)
from .pipeline import PipelineRunner
from .providers import (
    completed_trade_date,
    fetch_realtime_quotes,
)
from .storage import (
    ensure_directories,
    list_exports,
    load_json,
    load_status,
)


RUNNER = PipelineRunner()
_AUTOSTART_LOCK = threading.Lock()
_LAST_AUTOSTART_CHECK = 0.0


def dashboard_summary(payload: dict) -> dict:
    keys = (
        "snapshot_date",
        "generated_at",
        "market_regime",
        "counts",
        "overlap_matrix",
        "final_pool",
        "files",
        "source_summary",
        "disclaimer",
    )
    return {key: payload.get(key) for key in keys if key in payload}


def maybe_autostart() -> None:
    global _LAST_AUTOSTART_CHECK
    now = time.monotonic()
    if now - _LAST_AUTOSTART_CHECK < 30:
        return
    with _AUTOSTART_LOCK:
        if now - _LAST_AUTOSTART_CHECK < 30:
            return
        _LAST_AUTOSTART_CHECK = now
        if RUNNER.running:
            return
        status = load_status()
        try:
            target = completed_trade_date()
        except Exception:
            return
        dashboard = load_json(EXPORT_DIR / "latest_dashboard.json", {}) or {}
        if (
            status.get("state") not in {"running", "complete"}
            or dashboard.get("snapshot_date") != target
        ):
            RUNNER.start("all", "startup")


class WorkbenchHandler(SimpleHTTPRequestHandler):
    server_version = "StockWorkbench/1.0"

    def __init__(self, *args, **kwargs):  # noqa: ANN002, ANN003
        super().__init__(*args, directory=str(STATIC_DIR), **kwargs)

    def log_message(self, fmt: str, *args) -> None:  # noqa: ANN002
        if self.path.startswith("/api/"):
            return
        if sys.stderr is None:
            return
        try:
            super().log_message(fmt, *args)
        except (OSError, AttributeError, ValueError):
            return

    def send_json(self, payload: object, status: int = 200) -> None:
        body = json.dumps(
            payload, ensure_ascii=False, default=str, allow_nan=False
        ).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, path: Path, download_name: str | None = None) -> None:
        if not path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        data = path.read_bytes()
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        if download_name:
            self.send_header(
                "Content-Disposition",
                "attachment; filename=\"stock_export.csv\"; "
                f"filename*=UTF-8''{quote(download_name)}",
            )
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)
        if path == "/api/status":
            maybe_autostart()
            status = load_status()
            dashboard = load_json(EXPORT_DIR / "latest_dashboard.json", {}) or {}
            status["latest_snapshot"] = dashboard.get("snapshot_date")
            status["generated_at"] = dashboard.get("generated_at")
            status["running"] = RUNNER.running
            self.send_json(status)
            return
        if path == "/api/dashboard":
            requested = query.get("date", [None])[0]
            file = (
                EXPORT_DIR / f"dashboard_{requested}.json"
                if requested
                else EXPORT_DIR / "latest_dashboard.json"
            )
            payload = load_json(file)
            if payload is None:
                latest = load_status()
                self.send_json(
                    {
                        "state": "not_ready",
                        "message": latest.get("message", "尚无筛选结果"),
                        "status": latest,
                    },
                    status=HTTPStatus.ACCEPTED,
                )
            else:
                self.send_json(dashboard_summary(payload))
            return
        if path == "/api/experts":
            payload = load_json(EXPORT_DIR / "latest_dashboard.json", {}) or {}
            self.send_json(
                {
                    "snapshot_date": payload.get("snapshot_date"),
                    "experts": payload.get("experts", {}),
                }
            )
            return
        if path == "/api/scoring":
            payload = load_json(EXPORT_DIR / "latest_dashboard.json", {}) or {}
            self.send_json(
                {
                    "snapshot_date": payload.get("snapshot_date"),
                    "second_stage": payload.get("second_stage", []),
                }
            )
            return
        if path == "/api/tracking":
            payload = load_json(EXPORT_DIR / "tracking_latest.json")
            if payload is None:
                self.send_json(
                    {"state": "not_ready", "message": "模拟跟踪尚未生成"},
                    status=HTTPStatus.ACCEPTED,
                )
            else:
                self.send_json(payload)
            return
        if path == "/api/tracking/performance":
            payload = load_json(EXPORT_DIR / "tracking_performance_latest.json")
            if payload is None:
                self.send_json(
                    {"state": "not_ready", "message": "历史表现尚未生成"},
                    status=HTTPStatus.ACCEPTED,
                )
            else:
                self.send_json(payload)
            return
        if path.startswith("/api/tracking/"):
            combo_id = Path(path.rsplit("/", 1)[-1]).stem
            payload = load_json(EXPORT_DIR / "tracking_details" / f"{combo_id}.json")
            if payload is None:
                self.send_json({"error": "未找到组合档案"}, status=404)
            else:
                self.send_json(payload)
            return
        if path == "/api/sources":
            catalog = load_json(SOURCE_CATALOG_PATH, {})
            health = load_json(SOURCE_HEALTH_PATH, {"sources": []})
            health_index = {item["id"]: item for item in health.get("sources", [])}
            for category in catalog.get("categories", []):
                for source in category.get("sources", []):
                    source["runtime"] = health_index.get(source["id"], {})
            self.send_json(catalog)
            return
        if path == "/api/files":
            self.send_json({"files": list_exports()})
            return
        if path == "/api/events":
            file = ROOT / "runtime" / "run_events.jsonl"
            rows = []
            if file.exists():
                for line in file.read_text(encoding="utf-8").splitlines()[-120:]:
                    try:
                        rows.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
            self.send_json({"events": rows[-80:]})
            return
        if path.startswith("/api/stock/"):
            code = path.rsplit("/", 1)[-1]
            dashboard = load_json(EXPORT_DIR / "latest_dashboard.json", {}) or {}
            rows = [
                row
                for row in dashboard.get("second_stage", [])
                if str(row.get("code")) == code
            ]
            if not rows:
                all_experts = dashboard.get("experts", {})
                for expert in all_experts.values():
                    rows.extend(
                        [row for row in expert.get("top10", []) if str(row.get("code")) == code]
                    )
            if not rows:
                performance = load_json(EXPORT_DIR / "tracking_performance_latest.json", {}) or {}
                for cohort in performance.get("cohorts", []):
                    match = next(
                        (row for row in cohort.get("stocks", []) if str(row.get("code")) == code),
                        None,
                    )
                    if match:
                        rows.append({"code": match["code"], "name": match["name"]})
                        break
            price = dashboard.get("price_history", {}).get(code) or []
            if not price:
                snapshot = dashboard.get("snapshot_date")
                price = (
                    load_json(
                        EXPORT_DIR / "prices" / str(snapshot) / f"{code}.json",
                        [],
                    )
                    or []
                )
            if not price:
                price = load_json(EXPORT_DIR / "tracking_prices" / f"{code}.json", []) or []
            kline_as_of = (
                max((row.get("date", "") for row in price), default="")
                if price
                else ""
            )
            try:
                quote = fetch_realtime_quotes([code])
                if not quote.empty:
                    current = quote.iloc[-1]
                    timestamp = str(current.get("timestamp", ""))
                    quote_date = (
                        f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}"
                        if len(timestamp) >= 8
                        else datetime.now().strftime("%Y-%m-%d")
                    )
                    latest_snapshot_date = str(price[-1].get("date", "")) if price else ""
                    if (
                        quote_date > latest_snapshot_date
                        and float(current.get("price") or 0) > 0
                        and float(current.get("volume") or 0) > 0
                    ):
                        price.append(
                            {
                                "date": quote_date,
                                "open": current.get("open"),
                                "close": current.get("price"),
                                "high": current.get("high"),
                                "low": current.get("low"),
                                "amount": current.get("volume"),
                                "pct_change": current.get("pct_change"),
                                "turnover": current.get("turnover"),
                            }
                        )
                        kline_as_of = quote_date
            except Exception:
                pass
            if not rows and not price:
                self.send_json({"error": "未找到股票详情"}, status=404)
            else:
                self.send_json(
                    {
                        "stock": rows[0] if rows else {"code": code},
                        "price_history": price or [],
                        "kline_as_of": kline_as_of,
                    }
                )
            return
        if path.startswith("/files/"):
            name = path.split("/", 1)[1]
            safe = Path(name).name
            self.send_file(EXPORT_DIR / safe, download_name=safe)
            return
        if path.startswith("/evidence/"):
            name = path.split("/", 1)[1]
            safe = Path(name).name
            self.send_file(DATA_DIR / "evidence" / safe, download_name=safe)
            return
        if path == "/":
            self.path = "/index.html"
        return super().do_GET()

    def do_POST(self) -> None:  # noqa: N802
        if urlparse(self.path).path != "/api/refresh":
            self.send_json({"error": "not found"}, status=404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except (ValueError, json.JSONDecodeError):
            self.send_json({"error": "无效请求"}, status=400)
            return
        stage = payload.get("stage", "all")
        force = bool(payload.get("force", False))
        try:
            result = RUNNER.start(stage, "manual", force=force)
            self.send_json(result)
        except ValueError as exc:
            self.send_json({"accepted": False, "message": str(exc)}, status=400)


def serve(host: str = "127.0.0.1", port: int = 8765) -> None:
    ensure_directories()
    server = ThreadingHTTPServer((host, port), WorkbenchHandler)
    print(f"股票投资评估天团: http://{host}:{port}")
    threading.Timer(1.0, maybe_autostart).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()

