from __future__ import annotations

import sqlite3
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from stock_workbench.tracking import (
    HORIZONS,
    MarketDataGateway,
    TrackingEngine,
    compute_forward_metrics,
    compute_trailing_metrics,
)


class FakeMarket(MarketDataGateway):
    def __init__(self, histories: dict[str, pd.DataFrame], benchmark: pd.DataFrame):
        self.frames = {code: frame.copy() for code, frame in histories.items()}
        self.benchmark_frame = benchmark.copy()
        self._calendar = [str(item) for item in benchmark["date"].tolist()]

    def calendar(self) -> list[str]:
        return self._calendar

    def prefetch(self, codes, start: str, end: str) -> None:
        return None

    def history(self, code: str, start: str, end: str) -> pd.DataFrame:
        frame = self.frames.get(str(code).zfill(6), pd.DataFrame())
        if frame.empty:
            return frame
        return frame[(frame["date"] >= start) & (frame["date"] <= end)].reset_index(drop=True)

    def benchmark(self, start: str, end: str) -> pd.DataFrame:
        return self.benchmark_frame[
            (self.benchmark_frame["date"] >= start)
            & (self.benchmark_frame["date"] <= end)
        ].reset_index(drop=True)


def business_dates(start: str, end: str) -> list[str]:
    return [d.strftime("%Y-%m-%d") for d in pd.bdate_range(start, end)]


def price_frame(
    dates: list[str],
    base: float,
    *,
    missing: set[str] | None = None,
) -> pd.DataFrame:
    missing = missing or set()
    rows = [
        {
            "date": day,
            "open": base,
            "close": base,
            "high": base,
            "low": base,
            "amount": 1000.0,
        }
        for day in dates
        if day not in missing
    ]
    return pd.DataFrame(rows)


def dashboard(day: str, stocks: list[tuple[str, str, list[str]]]) -> dict:
    final_pool = []
    for rank, (code, name, experts) in enumerate(stocks, 1):
        final_pool.append(
            {
                "code": code,
                "name": name,
                "final_rank": rank,
                "expert_names_list": experts,
                "expert_hits": len(experts),
            }
        )
    return {"snapshot_date": day, "generated_at": f"{day}T22:00:00", "final_pool": final_pool}


class TrackingEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "tracking.sqlite3"
        self.dates = business_dates("2026-01-05", "2026-02-06")
        self.benchmark = price_frame(self.dates, 4000.0)
        self.market = FakeMarket(
            {
                "000001": price_frame(self.dates, 100.0),
                "000002": price_frame(self.dates, 120.0),
                "000004": price_frame(self.dates, 80.0),
                "000003": price_frame(self.dates, 50.0),
                "600000": price_frame(self.dates, 60.0),
            },
            self.benchmark,
        )
        self.horizons = (HORIZONS[0], HORIZONS[1])
        self.engine = TrackingEngine(
            self.db,
            self.market,
            horizons=self.horizons,
            export_dir=Path(self.temp.name) / "exports",
        )

    def tearDown(self) -> None:
        self.temp.cleanup()

    def query(self, sql: str, params=()) -> list[sqlite3.Row]:
        with self.engine.session() as conn:
            return list(conn.execute(sql, params))

    def test_only_observed_combinations_are_registered(self) -> None:
        self.engine.sync(
            dashboard(
                "2026-01-05",
                [
                    ("000001", "甲", ["芒格"]),
                    ("000002", "乙", ["芒格"]),
                    ("600000", "丙", ["费雪", "林奇"]),
                ],
            ),
            "2026-01-05",
        )
        combos = self.query("SELECT combo_id,display_name FROM combos ORDER BY combo_id")
        self.assertEqual(
            [row["combo_id"] for row in combos],
            ["fisher__lynch", "munger"],
        )
        self.assertEqual(
            self.query("SELECT COUNT(*) AS n FROM accounts")[0]["n"], 4
        )

        self.engine.sync(
            dashboard(
                "2026-01-06",
                [
                    ("000001", "甲", ["芒格"]),
                    ("000002", "乙", ["芒格"]),
                    ("000003", "丁", ["芒格", "费雪"]),
                    ("600000", "丙", ["费雪", "林奇"]),
                ],
            ),
            "2026-01-06",
        )
        combos = self.query("SELECT combo_id FROM combos ORDER BY combo_id")
        self.assertEqual(
            [row["combo_id"] for row in combos],
            ["fisher__lynch", "munger", "munger__fisher"],
        )
        self.assertEqual(self.query("SELECT COUNT(*) AS n FROM accounts")[0]["n"], 6)

    def test_entry_at_next_open_charges_fee_and_uses_default_discrete_logic(self) -> None:
        self.engine.sync(
            dashboard(
                "2026-01-05",
                [("000001", "甲", ["芒格"]), ("000002", "乙", ["芒格"])],
            ),
            "2026-01-05",
        )
        self.engine.sync(
            dashboard(
                "2026-01-06",
                [("000001", "甲", ["芒格"]), ("000002", "乙", ["芒格"])],
            ),
            "2026-01-06",
        )
        account_id = "munger__1w"
        trades = self.query(
            "SELECT * FROM trades WHERE account_id=? AND trade_date='2026-01-06' ORDER BY code",
            (account_id,),
        )
        self.assertEqual(len(trades), 2)
        self.assertTrue(all(row["side"] == "BUY" for row in trades))
        self.assertTrue(all(row["price"] == 100.0 or row["price"] == 120.0 for row in trades))
        self.assertAlmostEqual(sum(row["gross_amount"] + row["fee"] for row in trades), 1_000_000)
        self.assertAlmostEqual(sum(row["fee"] for row in trades), 1996.007984, places=5)
        nav = self.query(
            "SELECT nav,cash FROM nav_history WHERE account_id=? AND date='2026-01-06'",
            (account_id,),
        )[0]
        self.assertAlmostEqual(nav["cash"], 0.0, places=5)
        self.assertAlmostEqual(
            nav["nav"], (1_000_000 - sum(row["fee"] for row in trades)) / 1_000_000, places=7
        )
        self.engine.sync(
            dashboard(
                "2026-01-06",
                [("000001", "甲", ["芒格"]), ("000002", "乙", ["芒格"])],
            ),
            "2026-01-06",
        )
        self.assertEqual(
            self.query("SELECT COUNT(*) AS n FROM trades WHERE account_id=?", (account_id,))[0]["n"],
            2,
        )

    def test_review_keeps_overlap_shares_and_invests_sale_cash_in_new_stock(self) -> None:
        snapshots = [
            ("2026-01-05", [("000001", "甲", ["芒格"]), ("000002", "乙", ["芒格"])]),
            ("2026-01-06", [("000001", "甲", ["芒格"]), ("000002", "乙", ["芒格"])]),
            ("2026-01-07", [("000001", "甲", ["芒格"]), ("000002", "乙", ["芒格"])]),
            ("2026-01-08", [("000001", "甲", ["芒格"]), ("000002", "乙", ["芒格"])]),
            ("2026-01-09", [("000001", "甲", ["芒格"]), ("000004", "丁", ["芒格"])]),
            ("2026-01-12", [("000001", "甲", ["芒格"]), ("000004", "丁", ["芒格"])]),
        ]
        for day, stocks in snapshots:
            self.engine.sync(dashboard(day, stocks), day)
        account_id = "munger__1w"
        old_share = self.query(
            "SELECT shares FROM trades WHERE account_id=? AND code='000001' AND trade_date='2026-01-06'",
            (account_id,),
        )[0]["shares"]
        position = self.query(
            "SELECT shares FROM positions WHERE account_id=? AND code='000001'",
            (account_id,),
        )[0]
        self.assertEqual(position["shares"], old_share)
        codes = {
            row["code"]
            for row in self.query("SELECT code FROM positions WHERE account_id=?", (account_id,))
        }
        self.assertEqual(codes, {"000001", "000004"})
        sell = self.query(
            "SELECT * FROM trades WHERE account_id=? AND code='000002' AND trade_date='2026-01-12'",
            (account_id,),
        )[0]
        buy = self.query(
            "SELECT * FROM trades WHERE account_id=? AND code='000004' AND trade_date='2026-01-12'",
            (account_id,),
        )[0]
        self.assertEqual(sell["side"], "SELL")
        self.assertEqual(buy["side"], "BUY")
        self.assertAlmostEqual(buy["gross_amount"] + buy["fee"], sell["gross_amount"] - sell["fee"])
        rebalance = self.query(
            "SELECT * FROM rebalances WHERE account_id=? AND due_date='2026-01-12'",
            (account_id,),
        )[0]
        self.assertEqual(rebalance["status"], "已结算")
        self.assertIn("000001", rebalance["held_codes_json"])

    def test_suspended_position_is_retried_after_resumption(self) -> None:
        self.market.frames["000002"] = price_frame(
            self.dates, 120.0, missing={"2026-01-12"}
        )
        snapshots = [
            ("2026-01-05", [("000001", "甲", ["芒格"]), ("000002", "乙", ["芒格"])]),
            ("2026-01-06", [("000001", "甲", ["芒格"]), ("000002", "乙", ["芒格"])]),
            ("2026-01-09", [("000001", "甲", ["芒格"]), ("000004", "丁", ["芒格"])]),
            ("2026-01-12", [("000001", "甲", ["芒格"]), ("000004", "丁", ["芒格"])]),
            ("2026-01-13", [("000001", "甲", ["芒格"]), ("000004", "丁", ["芒格"])]),
        ]
        for day, stocks in snapshots:
            self.engine.sync(dashboard(day, stocks), day)
        account_id = "munger__1w"
        jan12 = self.query(
            "SELECT pending_sell_codes_json FROM rebalances "
            "WHERE account_id=? AND due_date='2026-01-12'",
            (account_id,),
        )
        self.assertIn("000002", jan12[0]["pending_sell_codes_json"])
        trade = self.query(
            "SELECT trade_date,reason FROM trades WHERE account_id=? AND code='000002' AND side='SELL'",
            (account_id,),
        )
        self.assertEqual(len(trade), 1)
        self.assertEqual(trade[0]["trade_date"], "2026-01-13")
        self.assertEqual(trade[0]["reason"], "复牌补卖")


class TrackingMetricTests(unittest.TestCase):
    def test_trailing_cagr_requires_full_five_years(self) -> None:
        start = date(2020, 12, 31)
        end = date(2025, 12, 31)
        dates = pd.bdate_range(start=start, end=end)
        rows = []
        for item in dates:
            elapsed = (item.date() - start).days / 365.2425
            close = 100 * (1.1 ** elapsed)
            rows.append({"date": item.date().isoformat(), "open": close, "close": close})
        full = compute_trailing_metrics(pd.DataFrame(rows), "2025-12-31")
        self.assertTrue(full["has_5y"])
        self.assertAlmostEqual(full["cagr_5y_pct"], 10.0, places=5)
        recent = compute_trailing_metrics(
            pd.DataFrame(rows)[pd.DataFrame(rows)["date"] >= "2024-01-02"],
            "2025-12-31",
        )
        self.assertFalse(recent["has_5y"])
        self.assertIsNone(recent["cagr_5y_pct"])
        self.assertIsNotNone(recent["since_listing_cagr_pct"])

    def test_forward_return_starts_at_next_open_and_matures_by_trading_days(self) -> None:
        dates = business_dates("2026-01-05", "2026-02-06")
        rows = []
        for index, day in enumerate(dates):
            close = 100.0 + index
            rows.append({"date": day, "open": 100.0 if index == 1 else close, "close": close})
        frame = pd.DataFrame(rows)
        result = compute_forward_metrics(frame, "2026-01-05", "2026-02-06")
        self.assertEqual(result["entry_date"], "2026-01-06")
        self.assertEqual(result["entry_open"], 100.0)
        expected_5 = frame.iloc[6]["close"] / 100.0 * 100 - 100
        self.assertTrue(result["milestones"]["5d"]["matured"])
        self.assertAlmostEqual(result["milestones"]["5d"]["return_pct"], expected_5)
        self.assertFalse(result["milestones"]["1250d"]["matured"])


if __name__ == "__main__":
    unittest.main()
