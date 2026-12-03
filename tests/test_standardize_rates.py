import json
from pathlib import Path
import subprocess
import sys
import unittest

TOOL = Path(__file__).resolve().parents[1] / "hltoolbox/standardize_rates.py"
HEADER = "stratum,a_success,a_total,b_success,b_total\n"


class StandardizedRates(unittest.TestCase):
    def run_tool(self, rows):
        return subprocess.run([sys.executable, "-B", TOOL], input=HEADER + rows, capture_output=True, text=True)

    def test_adjusting_same_population_reverses_crude_difference(self):
        run = self.run_tool("easy,81,90,10,10\nhard,1,10,18,90\n")
        self.assertEqual(run.returncode, 0, run.stderr)
        report = json.loads(run.stdout)
        self.assertAlmostEqual(report["raw"]["b_minus_a_pp"], -54)
        self.assertAlmostEqual(report["standardized"]["b_minus_a_pp"], 10)

    def test_weights_come_from_pooled_counts_and_ignore_empty_strata(self):
        run = self.run_tool("u,0,3,1,3\nv,0,1,1,1\nunused,0,0,0,0\n")
        self.assertEqual(run.returncode, 0, run.stderr)
        result = json.loads(run.stdout)
        self.assertEqual(result["pooled_weights"], {"u": 0.75, "v": 0.25, "unused": 0})
        self.assertAlmostEqual(result["standardized"]["b"], 0.5)

    def test_missing_support_preserves_raw_but_blocks_comparison(self):
        run = self.run_tool("both,2,4,1,3\nonly-a,1,2,0,0\n")
        self.assertEqual(run.returncode, 2)
        report = json.loads(run.stdout)
        self.assertEqual(report["missing_support"], ["only-a"])
        self.assertIsNone(report["standardized"])
        self.assertEqual(report["raw"]["a"], 0.5)

    def test_rejects_corrupt_denominators(self):
        run = self.run_tool("one,5,4,1,2\n")
        self.assertNotEqual(run.returncode, 0)
        self.assertFalse(run.stdout)
        self.assertIn("第 2 行", run.stderr)
