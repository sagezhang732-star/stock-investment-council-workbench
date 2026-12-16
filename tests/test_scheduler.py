from __future__ import annotations

import sys
import unittest
from unittest.mock import patch

import run_daily
from stock_workbench.providers import is_trade_date


class SchedulerTests(unittest.TestCase):
    def test_trade_calendar(self) -> None:
        self.assertTrue(is_trade_date("2026-12-16"))
        self.assertFalse(is_trade_date("2026-12-19"))
        self.assertFalse(is_trade_date("2026-10-01"))

    @patch("run_daily.append_event")
    @patch("run_daily.is_trade_date", return_value=False)
    @patch("run_daily.PipelineRunner")
    def test_non_trading_day_skips_all_work(
        self, runner, _is_trade_date, append_event
    ) -> None:
        with patch.object(sys, "argv", ["run_daily.py"]):
            self.assertEqual(run_daily.main(), 2)
        runner.assert_not_called()
        append_event.assert_called_once()


if __name__ == "__main__":
    unittest.main()
