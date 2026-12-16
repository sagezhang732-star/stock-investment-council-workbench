from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"
EXPORT = ROOT / "data" / "exports"
SITE = ROOT / "site"


def load_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return default


def write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str),
        encoding="utf-8",
    )


def ensure_safe_site_path() -> None:
    resolved = SITE.resolve()
    if resolved.parent != ROOT.resolve() or resolved.name != "site":
        raise RuntimeError(f"拒绝清理非项目站点目录: {resolved}")


def main() -> int:
    ensure_safe_site_path()
    if SITE.exists():
        shutil.rmtree(SITE)
    SITE.mkdir(parents=True)

    shutil.copy2(STATIC / "styles.css", SITE / "styles.css")
    shutil.copy2(STATIC / "app.js", SITE / "app.js")
    index = (STATIC / "index.html").read_text(encoding="utf-8")
    index = index.replace(
        "</head>",
        '  <meta name="app-mode" content="static">\n</head>',
    )
    (SITE / "index.html").write_text(index, encoding="utf-8")
    (SITE / "404.html").write_text(index, encoding="utf-8")
    (SITE / ".nojekyll").write_text("", encoding="utf-8")

    dashboard = load_json(EXPORT / "latest_dashboard.json", {})
    if not dashboard:
        raise RuntimeError("缺少 latest_dashboard.json，请先运行本地筛选")
    summary_keys = (
        "snapshot_date",
        "generated_at",
        "market_regime",
        "counts",
        "overlap_matrix",
        "final_pool",
        "source_summary",
        "disclaimer",
    )
    write_json(
        SITE / "api" / "summary.json",
        {key: dashboard.get(key) for key in summary_keys if key in dashboard},
    )
    write_json(
        SITE / "api" / "experts.json",
        {
            "snapshot_date": dashboard.get("snapshot_date"),
            "experts": dashboard.get("experts", {}),
        },
    )
    write_json(
        SITE / "api" / "scoring.json",
        {
            "snapshot_date": dashboard.get("snapshot_date"),
            "second_stage": dashboard.get("second_stage", []),
        },
    )
    snapshot = dashboard.get("snapshot_date")
    price_source = EXPORT / "prices" / str(snapshot)
    if price_source.exists():
        shutil.copytree(price_source, SITE / "api" / "prices")

    stage_names = (
        "universe",
        "financials",
        "expert_screen",
        "cross_match",
        "technical_market_sentiment",
        "export_validate",
    )
    counts = dict(dashboard.get("counts", {}))
    counts["validation_passed"] = sum(
        1
        for row in dashboard.get("second_stage", [])
        if row.get("validation_status") in {"通过", "部分通过"}
    )
    status = {
        "state": "complete",
        "mode": "public-snapshot",
        "target_date": dashboard.get("snapshot_date"),
        "latest_snapshot": dashboard.get("snapshot_date"),
        "generated_at": dashboard.get("generated_at"),
        "completed_at": dashboard.get("generated_at"),
        "running": False,
        "percent": 100,
        "message": "公网数据快照已发布",
        "last_error": None,
        "counts": counts,
        "stages": {
            name: {
                "state": "complete",
                "message": "已发布",
                "progress": 100,
                "started_at": None,
                "completed_at": dashboard.get("generated_at"),
            }
            for name in stage_names
        },
    }
    write_json(SITE / "api" / "status.json", status)

    catalog = load_json(ROOT / "config" / "source_catalog.json", {})
    health = load_json(ROOT / "data" / "source_health.json", {"sources": []})
    health_index = {item["id"]: item for item in health.get("sources", [])}
    for category in catalog.get("categories", []):
        for source in category.get("sources", []):
            source["runtime"] = health_index.get(source["id"], {})
    write_json(SITE / "api" / "sources.json", catalog)

    files = []
    (SITE / "files").mkdir(parents=True, exist_ok=True)
    for source in sorted(EXPORT.glob("*.csv"), reverse=True):
        path = SITE / "files" / source.name
        shutil.copy2(source, path)
        files.append(
            {
                "name": path.name,
                "size": path.stat().st_size,
                "updated_at": datetime.fromtimestamp(path.stat().st_mtime).isoformat(
                    timespec="seconds"
                ),
            }
        )
    write_json(SITE / "api" / "files.json", {"files": files})

    events_path = ROOT / "runtime" / "run_events.jsonl"
    events = []
    if events_path.exists():
        for line in events_path.read_text(encoding="utf-8").splitlines()[-80:]:
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    write_json(SITE / "api" / "events.json", {"events": events})

    evidence_source = ROOT / "data" / "evidence"
    if evidence_source.exists():
        shutil.copytree(evidence_source, SITE / "evidence")

    print(f"static site built: {SITE}")
    print(f"snapshot: {dashboard.get('snapshot_date')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

