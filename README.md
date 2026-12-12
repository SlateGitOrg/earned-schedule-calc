# earned-schedule-calc

[![CI](https://github.com/SlateGitOrg/earned-schedule-calc/actions/workflows/ci.yml/badge.svg)](https://github.com/SlateGitOrg/earned-schedule-calc/actions/workflows/ci.yml)

![earned-schedule-calc](assets/hero.png)

earned-schedule-calc applies Earned Schedule to EPC project controls. It generates a seeded set of substation projects, builds a live-formula Excel status workbook for one project that is still running (Earned Schedule by `MATCH` plus `INDEX` interpolation, all indices, per-account flags, forecasts), recalculates that workbook with a formula engine and compares every formula cell with a Python reference, and backtests duration and cost forecasts on 36 completed projects at fixed percent-complete checkpoints. All data is synthetic.

## The problem

The project-controls team at an EPC contractor that builds high-voltage substations reports earned value monthly to clients and to its own executives. Classic schedule performance is measured in dollars: SPI($) = EV / PV drifts back to 1.0 as any project nears completion, because at the end all planned value is earned. A job running three months late looks on schedule in its final third, and duration forecasts built on SPI($) arrive too late to act on.

Earned Schedule measures schedule performance in time instead. It finds the month in the baseline when the current earned value should have been earned, so SPI(t) for a late project ends at planned / actual duration, not at 1.0.

## How it works

```mermaid
flowchart LR
    G["generate<br/>seeded projects"] --> B["Baselines (PV)<br/>and monthly actuals (EV, AC)"]
    B --> W["build: live-formula workbook<br/>cumulative curves, ES by MATCH + INDEX,<br/>indices, forecasts, checks"]
    B --> R["Python reference<br/>earned_schedule_calc.reference"]
    W --> C["verify: recalculate with formulas,<br/>compare every formula cell"]
    R --> C
    B --> K["backtest: completed projects at<br/>25 / 50 / 75 / 90 percent earned"]
    K --> F["MAPE and bias of<br/>PD / SPI($), PD / SPI(t), EAC_CPI, EAC_composite"]
    G --> T["hidden truth of the live project"]
    T --> S["scores the live forecast<br/>against the real finish"]
```

Definitions, with `PV(m)` the cumulative planned value at the end of month `m` and `PV(0) = 0`:

| Quantity | Formula |
| --- | --- |
| CV, SV, CPI, SPI($) | EV - AC, EV - PV, EV / AC, EV / PV |
| C | number of whole months whose cumulative PV is at most EV |
| ES | C + (EV - PV(C)) / (PV(C+1) - PV(C)); once EV = BAC, ES is the baseline completion month (PD for the project) |
| SV(t), SPI(t) | ES - AT, ES / AT |
| IEAC(t) | PD / SPI(t) |
| EAC_CPI | BAC / CPI |
| EAC_composite | AC + (BAC - EV) / (CPI x SPI(t)) |
| TCPI | (BAC - EV) / (BAC - AC) |

The workbook sheets are `Baseline` and `Actuals` (values), `Status` (project curves and indices per month), `Accounts` (the same per control account, plus the flags TCPI - CPI > 0.10 and SPI(t) < 0.90), `Forecast` (finish month by both indices, EAC variants) and `Checks` (account sums against project totals). Formulas use only `SUM`, `MIN`, `MAX`, `IF`, `AND`, `INDEX`, `MATCH` and `ROUND`, about 1,000 formula cells in total.

## Quick start

Python 3.12 or newer.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

earned-schedule-calc generate --seed 9 --out data       # 36 completed projects, one live project
earned-schedule-calc build --data data --out out/status.xlsx
earned-schedule-calc verify out/status.xlsx --data data  # recalculates the workbook; takes up to a minute
earned-schedule-calc status --data data
earned-schedule-calc backtest --data data --out out/backtest.csv
```

`verify` exits 1 when any `Status`, `Accounts`, `Forecast` or `Checks` formula cell differs from the reference by more than 1e-6, and 2 when the workbook is missing. The workbook is written by openpyxl without cached values, so Excel or LibreOffice calculates it on opening.

## Example output

`earned-schedule-calc generate --seed 9 --out data`, `build` and `verify` print:

```text
Wrote 36 completed projects (20 finished late) and live project LIVE-01 to data
Wrote out/status.xlsx with 1030 formula cells
OK: 1030 formula cells match the reference within 1e-6
```

`earned-schedule-calc status --data data`:

```text
Project LIVE-01: planned 22 months, status month 14, 13 control accounts

BAC                    $   19,191,000
PV                     $   13,998,021
EV                     $   10,571,794
AC                     $   10,465,644
CPI                             1.010
SPI($)                          0.755
ES (months)                     11.75
SV(t) (months)                  -2.25
SPI(t)                          0.839

Finish by PD / SPI($)            29.1 months
Finish by PD / SPI(t)            26.2 months
EAC_CPI                $   18,998,306
EAC_composite          $   20,631,612
TCPI                            0.988

Flagged accounts (TCPI - CPI > 0.10, SPI(t) < 0.90):
  Account                                 CPI   TCPI  SPI(t)  Flags
  Civil                                 0.860   9.99   0.663  cost, schedule
  Transformer installation              1.076   0.94   0.774  schedule
  Switchgear and busbars                1.088   0.99   0.794  schedule
  Protection and control                0.880   1.08   0.920  cost
```

Civil is flagged for cost with TCPI at its 9.99 cap, which the reference applies when the remaining work cannot be done at any realistic efficiency. The accounts that are flagged only for schedule are the ones behind the transformer slip. An account that has earned its whole BAC has ES fixed at its own baseline completion month, never at the project's planned duration, so ES cannot run past what that account was ever planned to earn. Because AT keeps growing, the SPI(t) of a finished account drifts down each month; it is shown, but the schedule flag only applies to accounts with work still open, so finished accounts are never flagged.

`earned-schedule-calc backtest --data data --out out/backtest.csv`:

```text
Checkpoint Target    Method           n   MAPE %   Bias %
25%        duration  PD / SPI($)     36    11.02   -10.98
25%        duration  PD / SPI(t)     36     9.52    -9.49
25%        cost      EAC_CPI         36     2.08    -0.07
25%        cost      EAC_composite   36     3.59    -2.98
50%        duration  PD / SPI($)     36     8.07    -0.01
50%        duration  PD / SPI(t)     36     3.23    -2.81
50%        cost      EAC_CPI         36     0.95    -0.09
50%        cost      EAC_composite   36     3.23    +1.59
75%        duration  PD / SPI($)     36     4.74    -4.52
75%        duration  PD / SPI(t)     36     4.22    -3.88
75%        cost      EAC_CPI         36     0.42    -0.08
75%        cost      EAC_composite   36     1.13    +0.36
90%        duration  PD / SPI($)     36     5.21    -5.07
90%        duration  PD / SPI(t)     36     4.59    -4.34
90%        cost      EAC_CPI         36     0.32    -0.06
90%        cost      EAC_composite   36     0.54    +0.12

Wrote out/backtest.csv and backtest_detail.csv

Live project LIVE-01, scored against its hidden outcome (finish month 25):
  PD / SPI($)   29.1  error  +4.1
  PD / SPI(t)   26.2  error  +1.2
```

`PD / SPI(t)` has the lower duration MAPE than `PD / SPI($)` at all four checkpoints, and `PD / SPI($)` has clearly negative bias (it under-forecasts) at 25, 75 and 90 percent earned; at 50 percent its bias is -0.01 percent, which is zero for practical purposes (the tests assert the sign at all four checkpoints and a magnitude under 1.5 percent at 50). Across all 36 projects both duration methods have negative bias at every checkpoint (they under-forecast on average), which fits a slip that is only visible once the delayed accounts are due; this is a mean over all projects, not over late jobs only. The live project is a different case: it is about 55 percent earned with SPI($) = 0.755, so SPI($) has not yet drifted back toward 1.0, and both methods over-forecast its finish (+4.1 and +1.2 months), with `PD / SPI(t)` closer. Cost forecasts tighten as the job progresses. `EAC_composite` has a higher MAPE than `EAC_CPI` at every checkpoint on this data (a test asserts it); the backtest does not isolate why.

## Design decisions

- **Reference and workbook are separate implementations.** `earned_schedule_calc.reference` computes every metric in plain Python. `build_workbook` writes each formula together with the value the reference expects for that cell, and `verify` compares the recalculated file against those values. Because the formulas are recomputed by an independent engine, a wrong formula, a wrong range or a wrong sheet reference shows up as a mismatch. The cost is that the layout code knows both sides.
- **Tie-free match keys.** Excel's approximate `MATCH` returns the last of several equal values, while the `formulas` engine returns the first. An account's cumulative PV is flat before it starts and after it finishes, so ES would depend on the engine. Each cumulative curve has a key row `cum + month x 0.0001`, which is strictly increasing, and the lookup value is `EV + PD x 0.0001`. This picks the last month with cum <= EV in both engines as long as amounts are whole cents. Whole-cent amounts are an assumption of the workbook and of the data.
- **Explicit conventions for undefined cases.** CPI is 1 before any spend, SPI($) is 1 before any plan, TCPI is capped at 9.99 when work remains and the budget is spent, and an account that has earned nothing gets ES = min(AT, months with zero planned value), so an account not yet due is on schedule and one that was due is behind. They are documented in `reference.py` and written into the formulas.
- **Whole-dollar data.** Planned, earned and actual amounts are integers, so cumulative sums telescope exactly, the completion month is the first month with EV = BAC, and SPI($) at completion is exactly 1.0 in the tests.
- **The live project's outcome is a separate file.** `hidden_truth.json` holds the remaining months. `status`, `build` and `verify` never read it; only `backtest` loads it, to score the live forecast against the real finish month.
- **Engine noise is suppressed in one place.** The `formulas` package triggers `SyntaxWarning` while Python compiles its modules on first import and writes a progress bar to stderr. `earned_schedule_calc.recalc.recalculate` silences exactly those two, so test output stays clean and real warnings from the rest of the code still show.

## Testing

```bash
pytest -q
```

88 tests: the earned schedule fixture (cumulative PV 0, 100, 250, 450, 700, 900, 1000 and EV 600 at month 5 gives ES 3.6, SV(t) -1.4, SPI(t) 0.72, IEAC(t) 8.333, SPI($) 0.667), edge cases (EV = 0 with and without planned value in month one, EV inside the first month, EV = BAC with a curve that finishes before the planned duration, flat PV interval), generator determinism and its documented ranges, the recovery of the planted delays, SPI($) = 1.0 and SPI(t) = planned / actual at completion of every late job, the claims about the dollar and time indices and the backtest ordering (run on seed 9 and again on seed 10, which the generator was not tuned on), Excel-style rounding of the rounded forecast cells, a refusal to build when the forecast would divide by zero, verification of the `Checks` sheet, the live forecast against the hidden finish, finished accounts stopping at their own baseline completion month and never schedule-flagged, composite cost error above CPI error at every checkpoint, the live job's share earned, the cost flags (exactly Civil and Protection and control), conservation of PV, EV and AC between accounts and project, the function whitelist, the absence of error values, and the full recalculated workbook against the reference. The workbook is compiled and solved once per test session; that step takes from about 15 seconds to a minute.

## Project layout

```text
src/earned_schedule_calc/
  reference.py   metrics and conventions in plain Python
  model.py       Project, Truth and Dataset containers
  generator.py   seeded projects, planted delays, the live project
  dataset.py     CSV and JSON read and write
  workbook.py    live-formula workbook builder with expected values
  recalc.py      recalculation with the formulas engine
  verify.py      formula-cell comparison
  backtest.py    checkpoint backtest and live scoring
  report.py      text summary for status
  cli.py         typer commands
tests/           pytest suite
.github/workflows/ci.yml
```

## License

MIT, see `LICENSE`.
