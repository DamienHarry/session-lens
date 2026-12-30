#!/usr/bin/env python3
"""Audit dated closing prices against an explicitly bounded exchange calendar."""

import argparse
from bisect import bisect_left
import csv
from datetime import date
from decimal import Decimal, InvalidOperation
import io
import json
import os
from pathlib import Path
import re
import sys
from typing import Optional


MAX_INPUT_BYTES = 2 * 1024 * 1024
MAX_HISTORY_REFERENCES = 500_000
ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")


class InputError(ValueError):
    """Invalid audit inputs."""


def read_text(path: Path, kind: str) -> str:
    try:
        with path.open("rb") as stream:
            raw = stream.read(MAX_INPUT_BYTES + 1)
    except OSError as exc:
        raise InputError(f"cannot read {kind} {str(path)!r}: {exc.strerror or exc}") from exc
    if len(raw) > MAX_INPUT_BYTES:
        raise InputError(f"{kind} exceeds the {MAX_INPUT_BYTES}-byte input limit")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise InputError(f"{kind} must be UTF-8 text") from exc


def iso_date(value: object, context: str) -> str:
    if isinstance(value, str) and ISO_DATE.fullmatch(value):
        try:
            date.fromisoformat(value)
        except ValueError:
            pass
        else:
            return value
    raise InputError(f"{context} must be a valid date in YYYY-MM-DD form")


def check_close(value: str, context: str) -> None:
    value = value.strip()
    if NUMBER.fullmatch(value):
        try:
            amount = Decimal(value)
        except InvalidOperation:
            pass
        else:
            if amount.is_finite() and amount > 0:
                return
    raise InputError(f"{context} must be a positive finite closing price")


def parse_prices(raw: str) -> set[str]:
    reader = csv.reader(io.StringIO(raw, newline=""), strict=True)
    dates: set[str] = set()
    try:
        if next(reader, None) != ["date", "close"]:
            raise InputError("prices CSV must have the exact header date,close")
        for row in reader:
            line = f"prices CSV line {reader.line_num}"
            if len(row) != 2:
                raise InputError(f"{line} must have exactly two fields")
            session = iso_date(row[0], f"{line} date")
            if session in dates:
                raise InputError(f"{line} repeats date {session}")
            check_close(row[1], f"{line} close")
            dates.add(session)
    except csv.Error as exc:
        raise InputError(f"invalid prices CSV near line {reader.line_num}: {exc}") from exc
    return dates


def unique_keys(pairs: list) -> dict:
    result: dict = {}
    for key, value in pairs:
        if key in result:
            raise InputError("schedule JSON contains a duplicate object key")
        result[key] = value
    return result


def invalid_constant(value: str) -> None:
    raise InputError(f"schedule JSON contains an invalid constant: {value}")


def parse_schedule(raw: str) -> tuple[str, str, str, str, dict[str, bool]]:
    try:
        obj = json.loads(raw, object_pairs_hook=unique_keys, parse_constant=invalid_constant)
    except InputError:
        raise
    except (ValueError, RecursionError) as exc:
        raise InputError(f"invalid schedule JSON: {exc}") from exc
    if not isinstance(obj, dict):
        raise InputError("schedule JSON must be an object")
    labels = []
    for key in ("exchange", "source"):
        value = obj.get(key)
        if not isinstance(value, str) or not value.strip():
            raise InputError(f"schedule {key} must be a nonempty string")
        labels.append(value)
    start = iso_date(obj.get("coverage_start"), "schedule coverage_start")
    end = iso_date(obj.get("coverage_end"), "schedule coverage_end")
    if start > end:
        raise InputError("schedule coverage_start must not be after coverage_end")
    rows = obj.get("sessions")
    if not isinstance(rows, list):
        raise InputError("schedule sessions must be an array")
    sessions: dict[str, bool] = {}
    for index, row in enumerate(rows, 1):
        entry = f"schedule session {index}"
        if not isinstance(row, dict):
            raise InputError(f"{entry} must be an object")
        session = iso_date(row.get("date"), f"{entry} date")
        if not start <= session <= end:
            raise InputError(f"{entry} date {session} is outside the stated coverage")
        if session in sessions:
            raise InputError(f"{entry} repeats date {session}")
        early_close = row.get("early_close")
        if not isinstance(early_close, bool):
            raise InputError(f"{entry} early_close must be a boolean")
        sessions[session] = early_close
    return labels[0], labels[1], start, end, sessions


def build_folds(expected: list[str], observed: set[str], window: int) -> list[dict]:
    missing_indices = [i for i, session in enumerate(expected) if session not in observed]
    history_references = 0
    folds = []
    for i in range(window, len(expected)):
        left = bisect_left(missing_indices, i - window)
        right = bisect_left(missing_indices, i)
        history_references += right - left
        if history_references > MAX_HISTORY_REFERENCES:
            raise InputError(
                "fold output exceeds the history-reference limit; narrow the audit or reduce --window"
            )
        history = [expected[j] for j in missing_indices[left:right]]
        target_missing = expected[i] not in observed
        folds.append({
            "target": expected[i],
            "missing_target": target_missing,
            "missing_history": history,
            "eligible": not (target_missing or history),
        })
    return folds


def inventory(prices: Path, schedule: Path, start: str, end: str) -> tuple:
    """Parse both complete inputs, then apply the same explicit date bounds."""
    start = iso_date(start, "--start")
    end = iso_date(end, "--end")
    if start > end:
        raise InputError("--start must not be after --end")
    exchange, source, coverage_start, coverage_end, sessions = parse_schedule(
        read_text(schedule, "schedule JSON")
    )
    if not coverage_start <= start <= end <= coverage_end:
        raise InputError("requested interval is outside the stated schedule coverage")
    observed = {d for d in parse_prices(read_text(prices, "prices CSV")) if start <= d <= end}
    expected = sorted(d for d in sessions if start <= d <= end)
    return exchange, source, observed, expected, sessions


def make_plan(prices: Path, schedule: Path, start: str, end: str, window: int) -> dict:
    """Date-only interchange. Never let a consumer rely on a saved 'eligible' flag."""
    if type(window) is not int or not 2 <= window <= 1_000_000:
        raise InputError("a CloseCast plan requires --window between 2 and 1000000")
    _, _, observed, expected, _ = inventory(prices, schedule, start, end)
    return {
        "schema": "session-lens.plan.v1",
        "start": start,
        "end": end,
        "window": window,
        "expected": expected,
        "observed": sorted(observed),
    }


def audit(prices: Path, schedule: Path, start: str, end: str, window: Optional[int]) -> dict:
    if window is not None and (type(window) is not int or window < 1):
        raise InputError("window must be a positive integer")
    exchange, source, observed, expected, sessions = inventory(prices, schedule, start, end)
    expected_set = set(expected)
    folds = build_folds(expected, observed, window) if window is not None else []
    # Keep the three reasons disjoint. Adding their counts gives the number
    # of excluded folds even when adjacent dates are missing together.
    reasons = {"target_only": 0, "history_only": 0, "both": 0}
    for fold in folds:
        if fold["eligible"]:
            continue
        if fold["missing_target"]:
            reasons["both" if fold["missing_history"] else "target_only"] += 1
        else:
            reasons["history_only"] += 1
    return {
        "exchange": exchange,
        "source": source,
        "start": start,
        "end": end,
        "expected_sessions": len(expected),
        "observed_sessions": len(observed),
        "missing": [d for d in expected if d not in observed],
        "unexpected": sorted(observed - expected_set),
        "early_close_sessions": [d for d in expected if sessions[d]],
        "fold_summary": {
            "window": window, "planned": len(folds),
            "eligible": len(folds) - sum(reasons.values()), "excluded": reasons,
        } if window is not None else None,
        "folds": folds,
    }


def positive_window(value: str) -> int:
    if not re.fullmatch(r"[0-9]+", value):
        raise argparse.ArgumentTypeError("must be a positive integer")
    try:
        count = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a positive integer") from exc
    if count <= 0:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return count


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prices", type=Path, help="CSV with date,close columns")
    parser.add_argument("schedule", type=Path, help="bounded exchange schedule in JSON")
    parser.add_argument("--start", required=True, help="first date, inclusive (YYYY-MM-DD)")
    parser.add_argument("--end", required=True, help="last date, inclusive (YYYY-MM-DD)")
    parser.add_argument("--window", type=positive_window, help="number of prior expected sessions per fold")
    parser.add_argument("--format", choices=("report", "plan", "recovery"), default="report",
                        help="report gaps, export a dates-only plan, or optimize archive lookups")
    parser.add_argument("--budget", type=int, help="maximum closes to request with --format recovery")
    parser.add_argument("--counts", action="store_true", help="omit dates from a recovery report")
    parser.add_argument("--output", type=Path, help="save UTF-8 JSON to a new file")
    parser.add_argument("--check", action="store_true",
                        help="exit 1 on gaps, unexpected dates, or no targets for a requested window")
    args = parser.parse_args(argv)
    if args.format != "recovery" and (args.budget is not None or args.counts):
        parser.error("--budget and --counts apply only to --format recovery")
    if args.format == "recovery" and (args.window is None or args.budget is None):
        parser.error("recovery requires --window and --budget")
    try:
        if args.format == "recovery":
            from recovery import plan_recovery
            _, _, observed, expected, _ = inventory(args.prices, args.schedule, args.start, args.end)
            try:
                report = plan_recovery(expected, observed, args.window, args.budget, counts=args.counts)
            except ValueError as exc:
                raise InputError(str(exc)) from exc
        else:
            maker = make_plan if args.format == "plan" else audit
            report = maker(args.prices, args.schedule, args.start, args.end, args.window)
    except InputError as exc:
        parser.exit(2, f"{parser.prog}: error: {exc}\n")
    if args.format == "plan":
        issue = report["expected"] != report["observed"] or len(report["expected"]) <= args.window
    elif args.format == "recovery":
        issue = report["missing_count"] or report["unexpected_count"] or not report["planned_folds"]
    else:
        issue = report["missing"] or report["unexpected"] or (args.window is not None and not report["folds"])
    payload = json.dumps(report, indent=2) + "\n"
    if args.output is None:
        sys.stdout.write(payload)
    else:
        try:
            with open(args.output, "xb", opener=lambda path, flags: os.open(path, flags, 0o600)) as stream:
                stream.write(payload.encode("utf-8"))
        except OSError:
            parser.exit(2, "could not write JSON, choose a writable and unused file name\n")
    return 1 if args.check and issue else 0


if __name__ == "__main__":
    raise SystemExit(main())
