# Session Lens

**Find missing trading days before trusting a daily-price backtest.**

Session Lens compares a daily price CSV to a dated exchange schedule you supply.
It flags missing and unexpected observations and, optionally, tells you which
backtest windows have every planned observation. It is an offline preflight,
not a calendar generator, price estimator, or trading signal.

## Try an early-close case

Requires Python 3.9+ and no third-party packages.

```sh
python3 session_lens.py examples/missing-early-close.csv examples/nyse-december-2026.json --start 2026-12-21 --end 2026-12-30 --window 2
```

Expect December 24 to be missing, even though it was scheduled as a shortened
session. The December 25 exchange holiday is not missing. The December 24 fold
has no target; December 28 and 29 lack history. Only the December 23 and 30
folds are eligible. Replace the price input with `examples/complete.csv` to get
five eligible folds.

Why this matters: in the included **invented** prices, removing one row makes
a row-based peak-to-trough drawdown disappear (25% to 0%) without changing the
10% endpoint gain. The published [CloseCast](https://github.com/DamienHarry/closecast)
two-observation drift baseline also appears perfect on the incomplete CSV (MAE
0 vs. 21.6 on the full sample). Those are different evaluation samples; they do
not establish forecast quality. Session Lens does not compute or endorse either
metric or modify either upstream tool.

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
  records; otherwise missing endpoints may go undetected.
- **Windows:** `--window N` checks each target after the first N expected dates.
  A fold is eligible only if the target and all N preceding expected dates have
  a row. Unexpected rows never fill a missing expected date. A clean date check
  is not evidence that prices are accurate or that a backtest is free of bias.

The JSON report keeps inventory, date gaps, early closes, and optional fold
eligibility separate. `observed_sessions` counts price rows within the requested
dates, including unexpected rows. A successful run can report gaps; consumers
should inspect `missing`, `unexpected`, and fold `eligible` values explicitly.
Malformed inputs exit with status 2. Each input is limited to 2 MiB. Very large
gap histories require a narrower interval or a smaller window. No files are modified.

The bundled exchange schedule is a **ten-calendar-day excerpt**, not an annual
calendar. It is based on [NYSE Holidays & Trading Hours](https://www.nyse.com/trade/hours-calendars)
as checked 2026-12-06: December 24 is a scheduled 1 p.m. Eastern core close,
December 25 is closed, and December 26–27 are weekend days. An exchange being
open does not guarantee an individual security traded; an IPO, delisting, halt,
or vendor-specific coverage can explain a missing observation.

Run `python3 -m unittest -v` for regression tests. [MIT](LICENSE).
