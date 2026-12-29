"""Run with python3 -m unittest -v test_session_lens. No network or market feed."""

from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


CLI = Path(__file__).with_name("session_lens.py").resolve()
START, END = "2026-12-21", "2026-12-30"
SESSIONS = [f"2026-12-{day}" for day in (21, 22, 23, 24, 28, 29, 30)]
EARLY_CLOSE, HOLIDAY = "2026-12-24", "2026-12-25"
SOURCE = "https://www.nyse.com/trade/hours-calendars"


def schedule():
    # Regular NYSE equity sessions in this interval, as published by NYSE.
    return {
        "exchange": "NYSE",
        "source": SOURCE,
        "coverage_start": START,
        "coverage_end": END,
        "sessions": [{"date": day, "early_close": day == EARLY_CLOSE} for day in SESSIONS],
    }


def prices(days):
    # Synthetic closes: the fixture makes no statement about real prices.
    return "date,close\n" + "".join(f"{day},{100 + i}.25\n" for i, day in enumerate(days))


def run_cli(price_text, schedule_document, *, start=START, end=END, window=None, extra=()):
    with tempfile.TemporaryDirectory() as workspace:
        root = Path(workspace)
        price_path, schedule_path = root / "prices.csv", root / "schedule.json"
        price_path.write_text(price_text, encoding="utf-8")
        schedule_path.write_text(
            schedule_document if isinstance(schedule_document, str) else json.dumps(schedule_document),
            encoding="utf-8",
        )
        cmd = [sys.executable, str(CLI), str(price_path), str(schedule_path), "--start", start, "--end", end]
        if window is not None:
            cmd += ["--window", str(window)]
        cmd.extend(extra)
        return subprocess.run(cmd, cwd=root, capture_output=True, encoding="utf-8", check=False, timeout=15)


class SessionLensTests(unittest.TestCase):
    def report(self, price_text, schedule_document, **options):
        result = run_cli(price_text, schedule_document, **options)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def assert_rejected(self, price_text, schedule_document, **options):
        result = run_cli(price_text, schedule_document, **options)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertTrue(result.stderr.strip())
        self.assertEqual(result.stdout.strip(), "")
        self.assertNotIn("Traceback (most recent call last)", result.stderr)

    def test_complete_seven_session_fixture_with_early_close(self):
        report = self.report(prices(SESSIONS), schedule(), window=2)
        self.assertEqual(
            {key: report[key] for key in (
                "exchange", "source", "start", "end", "expected_sessions", "observed_sessions",
                "missing", "unexpected", "early_close_sessions",
            )},
            {
                "exchange": "NYSE", "source": SOURCE, "start": START, "end": END,
                "expected_sessions": 7, "observed_sessions": 7, "missing": [],
                "unexpected": [], "early_close_sessions": [EARLY_CLOSE],
            },
        )
        self.assertEqual(type(report["expected_sessions"]), int)
        self.assertEqual(type(report["observed_sessions"]), int)
        self.assertEqual(
            report["folds"],
            [{"target": day, "missing_target": False, "missing_history": [], "eligible": True}
             for day in SESSIONS[2:]],
        )

    def test_missing_interior_session_invalidates_target_and_its_next_two_histories(self):
        gap = "2026-12-23"
        report = self.report(prices(day for day in SESSIONS if day != gap), schedule(), window=2)
        self.assertEqual(report["missing"], [gap])
        self.assertEqual(report["observed_sessions"], 6)
        self.assertEqual(
            report["folds"],
            [
                {"target": gap, "missing_target": True, "missing_history": [], "eligible": False},
                {"target": EARLY_CLOSE, "missing_target": False, "missing_history": [gap], "eligible": False},
                {"target": "2026-12-28", "missing_target": False, "missing_history": [gap], "eligible": False},
                {"target": "2026-12-29", "missing_target": False, "missing_history": [], "eligible": True},
                {"target": END, "missing_target": False, "missing_history": [], "eligible": True},
            ],
        )

    def test_range_is_not_inferred_from_first_or_last_price(self):
        outside = ["2026-12-18", "2026-12-31"]
        report = self.report(prices([outside[0], *SESSIONS[1:-1], outside[1]]), schedule(), window=2)
        self.assertEqual(report["missing"], [START, END])
        self.assertEqual(report["unexpected"], [])
        self.assertEqual(report["observed_sessions"], 5)
        self.assertEqual(report["folds"][0]["missing_history"], [START])
        self.assertFalse(report["folds"][0]["eligible"])
        self.assertTrue(report["folds"][-1]["missing_target"])
        self.assertFalse(report["folds"][-1]["eligible"])

    def test_holiday_price_counts_as_observed_not_scheduled_or_warmup(self):
        report = self.report(prices(sorted([*SESSIONS, HOLIDAY])), schedule(), window=2)
        self.assertEqual(report["observed_sessions"], 8)
        self.assertEqual(report["expected_sessions"], 7)
        self.assertEqual(report["unexpected"], [HOLIDAY])
        self.assertEqual(report["missing"], [])
        self.assertEqual([row["target"] for row in report["folds"]], SESSIONS[2:])
        self.assertTrue(all(row["eligible"] for row in report["folds"]))

    def test_without_window_returns_no_folds(self):
        report = self.report(prices(SESSIONS), schedule())
        self.assertFalse(report.get("folds", []))

    def test_schedule_must_cover_both_requested_boundaries(self):
        self.assert_rejected(prices(SESSIONS), schedule(), start="2026-12-20")
        self.assert_rejected(prices(SESSIONS), schedule(), end="2026-12-31")

    def test_rejects_bad_intervals_and_windows(self):
        for options in (
            {"start": END, "end": START}, {"start": "20261221"}, {"end": "2026-12-32"},
            {"window": 0}, {"window": -1}, {"window": "two"},
        ):
            with self.subTest(options=options):
                self.assert_rejected(prices(SESSIONS), schedule(), **options)

    def test_rejects_malformed_prices(self):
        for sample in (
            "date,price\n2026-12-21,100\n",
            "date,close\n2026-12-21,100\n2026-12-21,101\n",
            "date,close\n2026-12-32,100\n",
            "date,close\n20261221,100\n",
            "date,close\n2026-12-21,0\n",
            "date,close\n2026-12-21,-2\n",
            "date,close\n2026-12-21,nan\n",
            "date,close\n2026-12-21,inf\n",
            "date,close\n2026-12-21,\n",
        ):
            with self.subTest(sample=sample):
                self.assert_rejected(sample, schedule())

    def test_rejects_malformed_schedule_json_and_session_rows(self):
        normal = schedule()
        string_early_close = deepcopy(normal)
        string_early_close["sessions"][0]["early_close"] = "false"
        missing_date = deepcopy(normal)
        del missing_date["sessions"][0]["date"]
        missing_flag = deepcopy(normal)
        del missing_flag["sessions"][0]["early_close"]
        for sample in (
            '{"sessions": ',
            [],
            {**normal, "source": {}},
            {**normal, "coverage_start": "invalid"},
            {**normal, "sessions": {"date": START, "early_close": False}},
            {**normal, "sessions": [*normal["sessions"], normal["sessions"][0]]},
            {**normal, "sessions": [*normal["sessions"], {"date": "2026-12-31", "early_close": False}]},
            string_early_close,
            missing_date,
            missing_flag,
        ):
            with self.subTest(sample=sample):
                self.assert_rejected(prices(SESSIONS), sample)



    def test_exclusions_are_disjoint_when_history_and_target_are_both_missing(self):
        report = self.report(prices(day for day in SESSIONS if day not in SESSIONS[2:4]), schedule(), window=2)
        self.assertEqual(report["fold_summary"], {
            "window": 2, "planned": 5, "eligible": 1,
            "excluded": {"target_only": 1, "history_only": 2, "both": 1},
        })
        self.assertIsNone(self.report(prices(SESSIONS), schedule())["fold_summary"])

    def test_plan_is_compact_sorted_and_contains_dates_only(self):
        observed = [*SESSIONS[1:], HOLIDAY]
        custom = {**schedule(), "exchange": "PRIVATE", "source": "LOCAL/PRIVATE"}
        report = self.report(prices(reversed(observed)), custom, window=2, extra=["--format", "plan"])
        self.assertEqual(report, {
            "schema": "session-lens.plan.v1", "start": START, "end": END,
            "expected": SESSIONS, "observed": sorted(observed), "window": 2,
        })
        for window in [None, 1, 1_000_001]:
            self.assert_rejected(prices(SESSIONS), schedule(), window=window, extra=["--format", "plan"])

    def test_check_keeps_json_distinct_from_malformed_input(self):
        for fmt in ("plan", "report"):
            for dates, window, status in [(SESSIONS, 2, 0), (SESSIONS[1:], 2, 1),
                                          (SESSIONS + [HOLIDAY], 2, 1), (SESSIONS, 7, 1)]:
                with self.subTest(fmt=fmt, dates=dates, window=window):
                    result = run_cli(prices(dates), schedule(), window=window, extra=["--check", "--format", fmt])
                    self.assertEqual(result.returncode, status, result.stderr)
                    self.assertIsInstance(json.loads(result.stdout), dict)
                    self.assertEqual(result.stderr, "")

    def test_every_missing_pattern_in_the_seven_day_excerpt(self):
        from session_lens import build_folds
        for mask in range(1 << len(SESSIONS)):
            observed = {d for i, d in enumerate(SESSIONS) if (mask >> i) & 1}
            observed.add(HOLIDAY)
            for width in range(1, 8):
                records = build_folds(SESSIONS, observed, width)
                for i, record in enumerate(records, width):
                    self.assertEqual(record["eligible"], set(SESSIONS[i-width:i+1]) <= observed)
                    self.assertEqual(record["missing_history"],
                                     [d for d in SESSIONS[i-width:i] if d not in observed])


if __name__ == "__main__":
    unittest.main()
