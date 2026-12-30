# Session Lens

**You can recover two missing prices. Which dates restore the most complete backtest windows?**

[中文说明](README.zh-CN.md) · [Example request](examples/request.json) · [Pricing sensitivity demo](https://damienharry.github.io/close-price-lab/)

Compare a closing-price CSV to a bounded exchange schedule. Find missing days,
list the affected lookbacks and choose the most useful records to request.
Python 3.9+ with the standard library. All examples use fictional prices.

## Why the best pair can skip the best single date

An archive has nine scheduled sessions. Three prices are missing. Each prediction
needs the target close and the preceding two closes.

| Request | Added targets | Total |
| --- | --- | ---: |
| None | None | 1 |
| Jan 6 | Jan 7, 8 | 3 |
| Jan 9, 12 | Jan 9, 12, 13, 14 | 5 |
| All three | All six | 7 |

The [price file](examples/recovery.csv) contains six closes. The
[schedule](examples/nine-sessions.json) includes all nine dates.
January 15 is the only intact target before any request.

```sh
python3 session_lens.py examples/recovery.csv examples/nine-sessions.json --start 2026-01-05 --end 2026-01-15 --window 2 --format recovery --budget 2
```

With one request, **Jan 6** restores two target dates. With two requests,
**Jan 9 and 12** restore four. Asking for Jan 6 first would leave room for
only one member of the better pair. Try `--budget 1`, `2` and `3`.

The tool maximizes eligible targets, then minimizes how many records are
needed. Each missing price costs one lookup. It never invents or writes a price.

- `request` gives the lexicographically earliest optimal set of dates.
- `required` occurs in **every** optimum. `alternatives` occur in some optimal
  sets. Replacements can be coupled. Picking arbitrary alternatives may fail.
- `optimal_sets` is an exact decimal string, even above 2⁵³. `by_budget` gives
  best coverage, minimum cost and tie counts for every smaller budget.
- `newly_eligible_targets` lists the windows gained if this request succeeds.
  `--counts` hides the dates. `--check` always evaluates the original inputs.

### How the search works

Treat each price that stays missing as a barrier. An intact run of length
`L` between barriers contributes `max(0, L − window)` targets. From each
barrier try retaining the next missing date, restoring it and retaining the
one after it, and so on within budget. A suffix table caches the best score,
cost and number of ways. A second pass counts optimal solutions passing through
each choice, and a final replay checks the proposed windows.

With `m` gaps and effective budget `b = min(m, budget)` the planner uses
`O((m+1)(b+1)²)` search steps and `O((m+1)(b+1))` table entries, plus a scan
of the dates. Recovery accepts windows from 1 through 1,000,000 and budgets
from 0 through 128. Keep `(m+1)(b+1)²` within 8,000,000. When no window is
possible the effective budget is zero. The [tests](test_recovery.py) enumerate
small histories, including exact ties and cases with no useful request.

## Try an early-close case

```sh
python3 session_lens.py examples/missing-early-close.csv examples/nyse-december-2026.json --start 2026-12-21 --end 2026-12-30 --window 2
```

Expect December 24 to be missing, even though it was scheduled as a shortened
session. The December 25 exchange holiday is not missing. The December 24 fold
has no target. December 28 and 29 lack history. Only the December 23 and 30
folds are eligible. Replace the price input with `examples/complete.csv` to get
five eligible folds.

In the included **invented** prices, removing one row makes
a row-based peak-to-trough drawdown disappear (25% to 0%) without changing the
10% endpoint gain. The published [CloseCast](https://github.com/DamienHarry/closecast)
two-observation drift baseline also appears perfect on the incomplete CSV (MAE
0 vs. 21.6 on the full sample). Those errors cover different sets of dates.
Use identical evaluation windows before comparing methods.

## Send the date plan to CloseCast and Close Price Lab

Use a window of at least 2. The plan contains only interval bounds, the window,
and ordered expected and observed dates. It omits prices, labels and paths.
The dates can still reveal which period you studied.

```sh
python3 session_lens.py examples/missing-early-close.csv examples/nyse-december-2026.json --start 2026-12-21 --end 2026-12-30 --window 2 --format plan --output session-lens.plan.json
python3 ../closecast/closecast.py examples/missing-early-close.csv --plan session-lens.plan.json
node ../close-price-lab/bounds.cjs examples/missing-early-close.csv --plan session-lens.plan.json --cap 36 --counts
```

The second command uses a sibling checkout of [CloseCast](https://github.com/DamienHarry/closecast).
It checks the CSV dates against the plan and reconstructs the eligible windows,
without trusting precomputed flags. Use strictly increasing dates and prices
representable by a positive finite double for this handoff. The plan does not
attest to price values or the accuracy of your schedule.

The third command uses Node 18+ and a sibling checkout of
[Close Price Lab](https://github.com/DamienHarry/close-price-lab). It gives
the same 2 of 5 usable windows. A hypothetical 36% step limit allows a
25.06% drawdown even though the observed closes all rise. The browser page
also reads the date plan. Use consistent unadjusted or adjusted prices.
The simplest common input is an ascending CSV with just `date,close`.

The regular report adds a **fold_summary** with disjoint counts for a missing
target alone, missing history alone, and both together. For the early-close
example those counts are 1, 2 and 0. With either format, `--check` preserves
the JSON and exits 1 for missing or unexpected dates or zero planned targets
when a window was requested. Without it, valid inputs exit 0 even with gaps.
Invalid input exits 2. Plan windows range from 2 to 1,000,000. The plan does
not expand missing histories, so its size grows with the number of dates.

## Audit your own extract

- **Prices:** one instrument, CSV with the exact two-column header `date,close`. Use the exchange's
  local session dates in `YYYY-MM-DD` format and positive finite prices. Do not
  fill absent dates with synthetic values. Duplicate dates are rejected.
- **Schedule:** JSON with `exchange`, `source`, `coverage_start`, `coverage_end`,
  and a `sessions` array of objects containing `date` and Boolean `early_close`.
  Your schedule must include **all** expected core sessions within its declared
  coverage. Omit closed days and include shortened ones. Use a dated, authoritative
  source and check for exceptional closures.
- **Bounds:** `--start` and `--end` are inclusive and must lie inside the declared
  schedule coverage. Set them from the intended extract, not its first and last
  records. Otherwise missing endpoints may go undetected.
- **Windows:** `--window N` checks each target after the first N expected dates.
  A fold is eligible only if the target and all N preceding expected dates have
  a row. Unexpected rows never fill a missing expected date. A clean date check
  is not evidence that prices are accurate or that a backtest is free of bias.

The JSON report keeps inventory, date gaps, early closes, and optional fold
eligibility separate. `observed_sessions` counts price rows within the requested
dates, including unexpected rows. A successful run can report gaps. Consumers
should inspect `missing`, `unexpected`, and fold `eligible` values explicitly.
Malformed inputs exit with status 2. Each input is limited to 2 MiB. Very large
gap histories require a narrower interval or a smaller window.

By default JSON goes to stdout. `--output FILE` writes a new UTF-8 file
directly and refuses to overwrite an existing file. It still writes the report
when `--check` exits 1. Keep raw reports and date plans private if needed.

The bundled exchange schedule is a **ten-calendar-day excerpt** based on [NYSE Holidays & Trading Hours](https://www.nyse.com/trade/hours-calendars)
as checked on 2026-12-06. December 24 is a scheduled 1 p.m. Eastern core close,
December 25 is closed, and December 26–27 are weekend days. An exchange being
open does not guarantee an individual security traded. An IPO, delisting, halt,
or vendor-specific coverage can explain a missing observation.

Run `python3 -m unittest -v` for regression tests. [MIT](LICENSE).
