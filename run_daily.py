from __future__ import annotations

import argparse

from stock_workbench.pipeline import PipelineRunner
from stock_workbench.providers import completed_trade_date
from stock_workbench.storage import load_status, save_status
from datetime import datetime


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", default="all")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--target-date", default=None)
    args = parser.parse_args()
    target = args.target_date or completed_trade_date()
    print(f"target trade date: {target}")
    try:
        PipelineRunner().run(
            stage=args.stage,
            mode="scheduled",
            target_date=args.target_date,
        )
    except Exception as exc:  # noqa: BLE001
        status = load_status()
        status["state"] = "failed"
        status["last_error"] = str(exc)
        status["message"] = f"运行失败：{exc}"
        status["completed_at"] = datetime.now().isoformat(timespec="seconds")
        save_status(status)
        raise
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

