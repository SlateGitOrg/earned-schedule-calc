"""Reference implementation of the earned value and earned schedule metrics.

Everything the workbook computes with formulas is computed here in plain Python, so the
two can be compared cell by cell. Amounts are whole dollars; months are whole numbers.

Conventions where the textbook formula is undefined:

* CPI is 1.0 while nothing has been spent, SPI($) is 1.0 while nothing was planned.
* ES for EV <= 0 is the number of months whose cumulative PV is still 0, capped at the
  status month: an account that was not due to start is on schedule, one that was due
  and earned nothing is behind.
* TCPI is capped at ``TCPI_CAP`` when work remains but the budget is already spent.
* An ``at`` of zero earned value returns ES = min(AT, months with zero cumulative PV). For a
  project whose first months carry planned value that is 0; when PV(1) = 0 the project is
  due to have started later, so ES stays on the status month (on schedule) or counts the
  empty months (behind).
* A performance factor CPI x SPI(t) that is not positive is replaced by 1.0 in
  EAC_composite, which then equals AC plus the remaining budget.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

import numpy as np

TCPI_CAP = 9.99
CPI_FLAG_GAP = 0.10
SPI_T_FLAG = 0.90


def cumulative(monthly: np.ndarray) -> np.ndarray:
    """Cumulative sums along the last axis with a leading month 0 equal to 0."""
    arr = np.asarray(monthly)
    zeros = np.zeros(arr.shape[:-1] + (1,), dtype=arr.dtype)
    return np.concatenate([zeros, np.cumsum(arr, axis=-1)], axis=-1)


def whole_months(cum_pv: np.ndarray, ev: float) -> int:
    """C: the last month whose cumulative PV is <= EV (month 0 counts, PV(0) = 0)."""
    return int(np.searchsorted(np.asarray(cum_pv), ev, side="right")) - 1


def earned_schedule(cum_pv: np.ndarray, ev: float, at: int | None = None) -> float:
    """ES = C + (EV - PV_C) / (PV_(C+1) - PV_C); once EV reaches the cumulative BAC, ES is the
    baseline completion month: the first month whose cumulative PV equals the BAC.

    For a project that is the planned duration (PD) whenever the last month carries planned
    value. A control account that is planned to finish earlier stops at its own baseline
    completion month, so a finished account is not credited with the project's later months.

    ``cum_pv[m]`` is the cumulative planned value at the end of month ``m`` (``cum_pv[0]``
    is 0). A flat interval cannot be selected as the interpolation interval, because C is the
    last month at or below EV, so the denominator is always positive. With ``at`` given, an
    EV of zero returns ``min(at, C)``.
    """
    cum = np.asarray(cum_pv, dtype=float)
    if ev >= cum[-1]:
        return float(np.searchsorted(cum, cum[-1], side="left"))
    c = whole_months(cum, ev)
    if ev <= 0:
        return float(c if at is None else min(at, c))
    return c + (ev - cum[c]) / (cum[c + 1] - cum[c])


def excel_round(x: float, digits: int = 0) -> float:
    """ROUND as Excel does it: half away from zero on the value's 15 significant digits.

    Python's ``round`` uses banker's rounding on the binary value, so a result such as 2.25
    would round to 2.2 there and 2.3 in Excel.
    """
    step = Decimal(1).scaleb(-digits)
    return float(Decimal(f"{x:.15g}").quantize(step, rounding=ROUND_HALF_UP))


def cost_performance(ev: float, ac: float) -> float:
    return ev / ac if ac > 0 else 1.0


def schedule_performance_cost(ev: float, pv: float) -> float:
    return ev / pv if pv > 0 else 1.0


def eac_cpi(bac: float, cpi: float) -> float:
    return bac / cpi if cpi > 0 else float(bac)


def eac_composite(bac: float, ev: float, ac: float, cpi: float, spi_t: float) -> float:
    factor = cpi * spi_t
    return ac + (bac - ev) / (factor if factor > 0 else 1.0)


def tcpi(bac: float, ev: float, ac: float) -> float:
    if bac - ev <= 0:
        return 0.0
    if bac - ac > 0:
        return min(TCPI_CAP, (bac - ev) / (bac - ac))
    return TCPI_CAP


@dataclass(frozen=True)
class Metrics:
    """Status of one project or account at a status month."""

    bac: float
    pv: float
    ev: float
    ac: float
    cv: float
    sv: float
    cpi: float
    spi_cost: float
    whole_months: int
    es: float
    sv_t: float
    spi_t: float
    finish_by_spi_cost: float
    finish_by_spi_t: float
    eac_cpi: float
    eac_composite: float
    tcpi: float


def metrics_at(cum_pv: np.ndarray, ev: float, ac: float, at: int) -> Metrics:
    """All indices for one cumulative PV curve (``len == PD + 1``) at status month ``at``.

    PV at a month after the planned finish is the full BAC. Finish forecasts divide the
    planned duration by an index and are NaN when that index is not positive.
    """
    cum = np.asarray(cum_pv, dtype=float)
    pd_ = len(cum) - 1
    bac = float(cum[-1])
    pv = float(cum[min(at, pd_)])
    cpi = cost_performance(ev, ac)
    spi_cost = schedule_performance_cost(ev, pv)
    c = whole_months(cum, ev)
    es = earned_schedule(cum, ev, at)
    spi_t = es / at
    return Metrics(
        bac=bac,
        pv=pv,
        ev=float(ev),
        ac=float(ac),
        cv=ev - ac,
        sv=ev - pv,
        cpi=cpi,
        spi_cost=spi_cost,
        whole_months=c,
        es=es,
        sv_t=es - at,
        spi_t=spi_t,
        finish_by_spi_cost=pd_ / spi_cost if spi_cost > 0 else float("nan"),
        finish_by_spi_t=pd_ / spi_t if spi_t > 0 else float("nan"),
        eac_cpi=eac_cpi(bac, cpi),
        eac_composite=eac_composite(bac, ev, ac, cpi, spi_t),
        tcpi=tcpi(bac, ev, ac),
    )


def cost_flag(m: Metrics) -> bool:
    return m.tcpi - m.cpi > CPI_FLAG_GAP


def schedule_flag(m: Metrics) -> bool:
    """SPI(t) below the threshold, for work that is still open.

    A finished account has ES fixed at its baseline completion month while AT keeps
    growing, so its SPI(t) falls with every month and says nothing about open work.
    """
    return m.ev < m.bac and m.spi_t < SPI_T_FLAG
