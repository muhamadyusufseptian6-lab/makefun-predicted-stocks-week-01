"""Offline checks: ranking, weights, risk locks, MPPM, entrypoint copy."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import strategy  # noqa: E402


def closes(start: float, daily: float, n: int = 15) -> list[float]:
    return [start * (1 + daily) ** i for i in range(n)]


class StrategyTests(unittest.TestCase):
    def setUp(self):
        self.data = {s: closes(100, 0.001) for s in strategy.MEGA}
        self.data["SPY"] = closes(500, 0.001)
        self.data["QQQ"] = closes(400, 0.002)
        self.data["SMH"] = closes(200, 0.003)
        self.data["NVDA"] = closes(100, 0.01)   # strongest
        self.data["AMD"] = closes(100, 0.008)
        self.data["LLY"] = closes(100, -0.01)   # weakest

    def test_ranking_puts_strongest_first(self):
        ranked = strategy.rank_relative_strength(self.data)
        self.assertEqual(ranked[0][0], "NVDA")
        self.assertEqual(ranked[-1][0], "LLY")

    def test_weights_sum_to_cap_with_trend_on(self):
        w = strategy.target_weights(self.data)
        self.assertAlmostEqual(sum(w.values()), strategy.MAX_GROSS)
        self.assertEqual(w["TQQQ"], strategy.TQQQ_WEIGHT)
        self.assertEqual(w["SOXL"], strategy.SOXL_WEIGHT)
        self.assertNotIn("LLY", w)

    def test_trend_off_means_cash_not_short(self):
        self.data["QQQ"] = closes(400, -0.002)
        self.data["SMH"] = closes(200, -0.003)
        w = strategy.target_weights(self.data)
        self.assertNotIn("TQQQ", w)
        self.assertNotIn("SOXL", w)
        self.assertTrue(all(v > 0 for v in w.values()))

    def test_risk_locks(self):
        self.assertEqual(strategy.risk_action(100_000, 100_000), "trade")
        self.assertEqual(strategy.risk_action(97_400, 100_000),
                         "flatten_session")
        self.assertEqual(strategy.risk_action(107_500, 107_500),
                         "flatten_stop")
        self.assertEqual(strategy.risk_action(94_000, 96_000),
                         "flatten_stop")

    def test_mppm_flat_is_zero_and_gain_beats_loss(self):
        self.assertAlmostEqual(strategy.mppm_gamma10([0.0] * 5), 0.0)
        self.assertGreater(strategy.mppm_gamma10([0.01] * 5), 0)
        self.assertLess(strategy.mppm_gamma10([-0.01] * 5), 0)
        # gamma=10: one -5% split hurts more than one +5% split helps
        self.assertLess(abs(strategy.mppm_gamma10([0.05, 0, 0, 0, 0])),
                        abs(strategy.mppm_gamma10([-0.05, 0, 0, 0, 0])))

    def test_entrypoint_copies_predicted_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            env = {**os.environ, "MAKEFUN_BOT_DIR": str(ROOT),
                   "MAKEFUN_OUTPUT_DIR": str(out)}
            subprocess.run([sys.executable, str(ROOT / "main.py")],
                           env=env, check=True)
            copied = (out / "PREDICTED.json").read_bytes()
            self.assertEqual(copied, (ROOT / "PREDICTED.json").read_bytes())
            doc = json.loads(copied)
            self.assertIn("handle", doc)
            self.assertIn("signature", doc["receipt"])


if __name__ == "__main__":
    unittest.main()
