from __future__ import annotations

import unittest
from pathlib import Path

import pandas as pd

from stock_workbench.config import EXPERT_SPECS
from stock_workbench.storage import (
    EXPERT_TEMPLATE_COLUMNS,
    SECOND_STAGE_TEMPLATE_COLUMNS,
)


ROOT = Path(__file__).resolve().parent.parent
SNAPSHOT = "2026-12-11"


class OutputInvariantTests(unittest.TestCase):
    def test_expert_weights_sum_to_100(self) -> None:
        for expert in EXPERT_SPECS:
            self.assertAlmostEqual(sum(expert.weights.values()), 100)

    def test_expert_export(self) -> None:
        frame = pd.read_csv(
            ROOT / "data" / "exports" / f"专家筛选_{SNAPSHOT}.csv",
            dtype={"code": str},
        )
        self.assertEqual(len(frame), frame["code"].nunique())
        self.assertTrue(set(EXPERT_TEMPLATE_COLUMNS).issubset(frame.columns))
        for expert in EXPERT_SPECS:
            self.assertEqual(int(frame[f"top10_{expert.id}"].sum()), 10)

    def test_second_stage_export(self) -> None:
        frame = pd.read_csv(
            ROOT / "data" / "exports" / f"二阶段评分_{SNAPSHOT}.csv",
            dtype={"code": str},
        )
        self.assertTrue(set(SECOND_STAGE_TEMPLATE_COLUMNS).issubset(frame.columns))
        self.assertEqual(int(frame["final_pool"].sum()), 6)
        self.assertEqual(
            sorted(frame.loc[frame["final_pool"], "final_rank"].astype(int)),
            list(range(1, 7)),
        )
        for column in ("technical_score", "market_score", "sentiment_score", "second_stage_score"):
            self.assertTrue(frame[column].between(0, 100).all(), column)


if __name__ == "__main__":
    unittest.main()
