"""Tests of the archive lookup planner, including exact ties."""

import json
import os
import tempfile
import unittest
from itertools import combinations
from math import comb
from pathlib import Path

from recovery import plan_recovery
from test_session_lens import SESSIONS, prices, run_cli, schedule

ROOT = Path(__file__).resolve().parent


def exhaustive(days, seen, w, k):
    holes = sorted(set(days) - set(seen))

    def eligible(s):
        return [
            d for i, d in enumerate(days) if i >= w and set(days[i - w : i + 1]) <= s
        ]

    before = eligible(seen)
    groups = {}
    for n in range(min(len(holes), k) + 1):
        for subset in combinations(holes, n):
            score = eligible(seen | set(subset))
            groups.setdefault((len(score), -len(subset)), []).append((subset, score))
    (best, used) = max(groups)
    winners = groups[(best, used)]
    selected, targets = winners[0]
    required = set.intersection(*(set(x) for x, _ in winners))
    union = set.union(*(set(x) for x, _ in winners))
    return {
        "request": list(selected),
        "newly_eligible_targets": [d for d in targets if d not in before],
        "eligible_before": len(before),
        "eligible_if_recovered": best,
        "requested_count": -used,
        "optimal_sets": str(len(winners)),
        "required": sorted(required),
        "alternatives": sorted(union - required),
    }


class RecoveryTests(unittest.TestCase):
    def test_all_small_patterns_and_budgets(self):
        days = list("abcdefg")
        for mask in range(1 << len(days)):
            seen = {d for i, d in enumerate(days) if mask >> i & 1}
            for width in (1, 2, 4, 8):
                for budget in (0, 1, 2, 3):
                    expected = exhaustive(days, seen, width, budget)
                    result = plan_recovery(days, seen, width, budget)
                    self.assertEqual(
                        {k: result[k] for k in expected},
                        expected,
                        (mask, width, budget),
                    )

    def test_best_single_day_is_absent_from_the_best_pair(self):
        schedule_data = json.loads((ROOT / "examples/nine-sessions.json").read_bytes())
        days = [d["date"] for d in schedule_data["sessions"]]
        rows = (ROOT / "examples/recovery.csv").read_text(encoding="utf-8").splitlines()
        observed = {r.split(",")[0] for r in rows[1:]}
        single = plan_recovery(days, observed, 2, 1)
        pair = plan_recovery(days, observed, 2, 2)
        self.assertEqual(single["request"], ["2026-01-06"])
        self.assertEqual(
            pair, json.loads((ROOT / "examples/request.json").read_bytes())
        )
        self.assertEqual(pair["request"], ["2026-01-09", "2026-01-12"])
        self.assertEqual([s["eligible"] for s in pair["by_budget"]], [1, 3, 5])

    def test_required_and_replacement_candidates(self):
        plan = plan_recovery(list("abcdefghij"), set("efghi"), 2, 2)
        self.assertEqual(plan["optimal_sets"], "2")
        self.assertEqual(plan["required"], ["d"])
        self.assertEqual(plan["alternatives"], ["c", "j"])
        self.assertEqual(plan["request"], ["c", "d"])

    def test_exact_large_counts_are_strings(self):
        # Every isolated missing row recovers the same two eligible folds.
        days = [f"day{i:03d}" for i in range(211)]
        seen = {d for i, d in enumerate(days) if i % 3 != 1}
        result = plan_recovery(days, seen, 1, 35)
        self.assertEqual(result["optimal_sets"], str(comb(70, 35)))
        self.assertGreater(int(result["optimal_sets"]), 2**53)
        self.assertEqual(result["required"], [])
        self.assertEqual(result["alternative_count"], 70)

    def test_useless_or_excess_requests_are_never_required(self):
        days = list("abcde")
        zero = plan_recovery(days, {"foreign"}, 3, 2)
        self.assertEqual(zero["request"], [])
        self.assertEqual(zero["unused_budget"], 2)
        self.assertEqual(zero["unexpected_count"], 1)
        self.assertEqual(zero["optimal_sets"], "1")
        for expected, observed, w in [
            ([], set(), 1),
            (days, {"c"}, 5),
            (days, set(days), 2),
        ]:
            result = plan_recovery(expected, observed, w, 10)
            self.assertEqual(result["unused_budget"], 10)
            self.assertEqual(result["requested_count"], 0)

    def test_window_budget_limits_and_invalid_order(self):
        for width, k in [
            (0, 1),
            (1, False),
            (True, 1),
            (1, -1),
            (1, 129),
            (1, 1.5),
            (1000001, 0),
        ]:
            with self.assertRaises(ValueError):
                plan_recovery(["a"], set(), width, k)
        with self.assertRaises(ValueError):
            plan_recovery(["b", "a"], set(), 2, 2)
        with self.assertRaises(ValueError):
            plan_recovery(["a", "a"], set(), 2, 2)
        with self.assertRaisesRegex(ValueError, "too large"):
            plan_recovery([f"{i:06d}" for i in range(600)], set(), 2, 128)

    def test_cli_keeps_audit_failure_separate_from_conditional_improvement(self):
        csv = prices([d for d in SESSIONS if d != "2026-12-24"])
        result = run_cli(
            csv,
            schedule(),
            window=2,
            extra=["--format", "recovery", "--budget", "1", "--counts", "--check"],
        )
        report = json.loads(result.stdout)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(report["eligible_if_recovered"], 5)
        self.assertEqual(report["eligible_before"], 2)
        self.assertNotIn("2026", result.stdout)
        self.assertNotIn("NYSE", result.stdout)
        self.assertNotIn("100.25", result.stdout)

    def test_output_is_utf8_exclusive_and_keeps_check_exit(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "session-lens.plan.json"
            args = ["--format", "plan", "--output", str(path), "--check"]
            initial = run_cli(prices(SESSIONS[:-1]), schedule(), window=2, extra=args)
            self.assertEqual(initial.returncode, 1)
            self.assertEqual(initial.stdout, "")
            data = path.read_bytes()
            self.assertFalse(data.startswith(b"\xef\xbb\xbf"))
            self.assertEqual(json.loads(data.decode("utf8"))["observed"], SESSIONS[:-1])
            if os.name == "posix":
                self.assertEqual(path.stat().st_mode & 0o077, 0)
            again = run_cli(prices(SESSIONS), schedule(), window=2, extra=args)
            self.assertEqual(again.returncode, 2)
            self.assertEqual(path.read_bytes(), data)

    def test_cli_rejects_partial_or_ambiguous_requests(self):
        for options in [
            ["--format", "recovery"],
            ["--budget", "1"],
            ["--counts"],
            ["--format", "recovery", "--budget", "129"],
            ["--format", "plan", "--budget", "1"],
        ]:
            result = run_cli(prices(SESSIONS), schedule(), window=2, extra=options)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
