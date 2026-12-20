from __future__ import annotations

import unittest

import pandas as pd

from stock_workbench.scoring import market_metrics


class MarketMetricTypeTests(unittest.TestCase):
    def test_string_prices_are_coerced_before_pct_change(self) -> None:
        dates = pd.bdate_range("2025-01-02", periods=100)
        stock = pd.DataFrame(
            {
                "date": dates.strftime("%Y-%m-%d"),
                "close": [f"{100 + index * 0.2:.2f}" for index in range(100)],
            }
        )
        index = pd.DataFrame(
            {
                "date": dates.strftime("%Y-%m-%d"),
                "close": [f"{4000 + index * 2:.2f}" for index in range(100)],
            }
        )
        result = market_metrics({}, stock, index, 50.0, 0.0, 50.0)
        self.assertTrue(result)
        self.assertTrue(all(value == value for value in result.values()))


if __name__ == "__main__":
    unittest.main()
