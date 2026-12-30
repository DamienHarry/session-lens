"""Maximize intact target + history windows under an archive lookup budget.

Only the expected dates and coverage flags enter this calculation. The
canonical answer is the earliest of all maximum-score, minimum-size sets.
"""

from itertools import accumulate

MAX_BUDGET = 128
MAX_WORK = 8_000_000


def _choices(i, available, walls, width, dp):
    """Pick the next missing date LEFT unrecovered, or the right sentinel."""
    last = min(i + available + 1, len(walls) - 1)
    for j in range(i + 1, last + 1):
        cost = j - i - 1
        benefit = max(0, walls[j] - walls[i] - 1 - width)
        tail_score, tail_used, ways, _ = dp[j][available - cost]
        yield benefit + tail_score, cost + tail_used, ways, j


def _table(walls, width, budget):
    dp = [None] * len(walls)
    # Each empty suffix has one optimal subset, even with spare budget.
    dp[-1] = [(0, 0, 1, None)] * (budget + 1)
    for i in range(len(walls) - 2, -1, -1):
        row = []
        for b in range(budget + 1):
            best = -1
            used = count = 0
            following = None
            for score, cost, ways, j in _choices(i, b, walls, width, dp):
                if score > best or (score == best and cost < used):
                    best, used, count, following = score, cost, ways, j
                elif score == best and cost == used:
                    count += ways
                    # A later retained gap picks the earlier missing dates.
                    following = j
            row.append((best, used, count, following))
        dp[i] = row
    return dp


def _participation(walls, width, budget, dp):
    """Count optimal subsets containing each date, without listing the sets."""
    flow = [{} for _ in walls]
    flow[0][budget] = 1
    deltas = [0] * (len(walls) - 1)
    for i in range(len(walls) - 1):
        for b, prefixes in flow[i].items():
            best, used, _, _ = dp[i][b]
            for score, cost, suffixes, j in _choices(i, b, walls, width, dp):
                if score != best or cost != used:
                    continue
                rest = b - (j - i - 1)
                flow[j][rest] = flow[j].get(rest, 0) + prefixes
                # This edge restores missing items [i, j-1).
                deltas[i] += prefixes * suffixes
                deltas[j - 1] -= prefixes * suffixes
        flow[i].clear()
    if sum(flow[-1].values()) != dp[0][budget][2]:
        raise RuntimeError("internal path count mismatch")
    return list(accumulate(deltas))[:-1]


def plan_recovery(expected, observed, window, budget, *, counts=False):
    """Select an optimal request from ordered expected dates and observed labels.

    The cost of recovering one price is one. Dates outside the supplied list
    never replace a missing observation. This function does not invent prices.
    """
    if type(window) is not int or window < 1 or window > 1_000_000:
        raise ValueError("use --window from 1 through 1000000 for recovery")
    if type(budget) is not int or not 0 <= budget <= MAX_BUDGET:
        raise ValueError(f"use --budget from 0 through {MAX_BUDGET}")
    if (
        not isinstance(expected, list)
        or not all(isinstance(d, str) for d in expected)
        or sorted(set(expected)) != expected
    ):
        raise ValueError("expected session labels must be unique and ascending")
    observed = set(observed)
    n = len(expected)
    missing = [i for i, d in enumerate(expected) if d not in observed]
    total = len(missing)
    b = min(total, budget) if n > window else 0
    if (total + 1) * (b + 1) ** 2 > MAX_WORK:
        raise ValueError(
            "recovery search too large, narrow the interval or lower --budget"
        )

    walls = [-1] + missing + [n]
    dp = _table(walls, window, b)
    best, used, ways, _ = dp[0][b]
    original = dp[0][0][0]
    hits = _participation(walls, window, b, dp)
    forced = [expected[index] for index, count in zip(missing, hits) if count == ways]
    alternatives = [
        expected[index] for index, count in zip(missing, hits) if 0 < count < ways
    ]
    if sum(hits) != used * ways:
        raise RuntimeError("internal participation count mismatch")

    # Replay the canonical optimum and verify it directly against each window.
    selected = []
    i, left = 0, b
    while i + 1 < len(walls):
        j = dp[i][left][3]
        selected.extend(expected[d] for d in missing[i : j - 1])
        left -= j - i - 1
        i = j
    requested = set(selected)
    original_gap = remaining_gap = -1
    new_targets = []
    for i, day in enumerate(expected):
        if day not in observed:
            original_gap = i
            if day not in requested:
                remaining_gap = i
        if i >= window and remaining_gap < i - window <= original_gap:
            new_targets.append(day)
    if best - original != len(new_targets) or used != len(selected):
        raise RuntimeError("internal coverage replay mismatch")

    report = {
        "schema": "session-lens.recovery.v1",
        "window": window,
        "budget": budget,
        "expected_sessions": n,
        "missing_count": total,
        "unexpected_count": len(observed - set(expected)),
        "planned_folds": max(0, n - window),
        "eligible_before": original,
        "eligible_if_recovered": best,
        "newly_eligible_count": best - original,
        "requested_count": used,
        "unused_budget": budget - used,
        "optimal_sets": str(ways),
        "required_count": len(forced),
        "alternative_count": len(alternatives),
        "by_budget": [
            {
                "budget": k,
                "eligible": dp[0][min(k, b)][0],
                "needed": dp[0][min(k, b)][1],
                "optimal_sets": str(dp[0][min(k, b)][2]),
            }
            for k in range(budget + 1)
        ],
    }
    if not counts:
        report.update(
            request=selected,
            required=forced,
            alternatives=alternatives,
            newly_eligible_targets=new_targets,
        )
    return report
