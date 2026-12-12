"""Seeded generator for completed substation projects and one live project.

Realistic properties
--------------------
* 14-26 month baselines, 10-16 control accounts, budgets of $0.2M-$4M per account.
* Planned value follows a beta-shaped S-curve inside each account's baseline window.
* Actuals follow the same curve shifted and stretched per account; EV and AC are whole
  dollars, and AC = EV / productivity with productivity between 0.85 and 1.10.
* Planted pattern: 40% of the completed projects (14 of 36) suffer a transformer delivery
  slip of 1-4 months that pushes transformer installation, testing and commissioning, and
  handover. Those jobs finish late while the dollar index recovers to 1.0.
* The live project is at month 14 of 22 with a 3-month transformer slip, and overruns on
  civil and protection and control. Its remaining months are simulated into ``Truth``.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache

import numpy as np

from earned_schedule_calc.model import Dataset, Project, Truth

N_COMPLETED = 36
DELAYED_SHARE = 0.4
IN_FLIGHT_ID = "LIVE-01"
IN_FLIGHT_PLANNED = 22
IN_FLIGHT_MONTH = 14
IN_FLIGHT_DELAY = 3
MAX_OVERRUN_MONTHS = 14
IN_FLIGHT_PACE = 1.03
CIVIL = "Civil"
PROTECTION = "Protection and control"
TRANSFORMER = "Transformer installation"
BUDGET_MIN = 200_000
BUDGET_MAX = 4_000_000
PRODUCTIVITY_MIN = 0.85
PRODUCTIVITY_MAX = 1.10


@dataclass(frozen=True)
class AccountSpec:
    name: str
    start: float
    end: float
    weight: float
    core: bool
    after_transformer: bool = False


SPECS: tuple[AccountSpec, ...] = (
    AccountSpec("Engineering and procurement", 0.00, 0.28, 1.0, True),
    AccountSpec(CIVIL, 0.04, 0.50, 2.0, True),
    AccountSpec("Foundations", 0.10, 0.40, 2.0, True),
    AccountSpec("Grounding and lightning protection", 0.12, 0.50, 0.6, True),
    AccountSpec("Steel structures", 0.22, 0.58, 2.2, True),
    AccountSpec(TRANSFORMER, 0.38, 0.68, 4.0, True, True),
    AccountSpec("Switchgear and busbars", 0.45, 0.74, 2.4, True, True),
    AccountSpec(PROTECTION, 0.40, 0.86, 2.0, True),
    AccountSpec("Cabling", 0.50, 0.88, 1.8, True),
    AccountSpec("Testing and commissioning", 0.76, 1.00, 2.0, True, True),
    AccountSpec("Roads and fencing", 0.05, 0.30, 0.4, False),
    AccountSpec("Oil containment and drainage", 0.18, 0.45, 0.5, False),
    AccountSpec("Control building", 0.20, 0.62, 1.4, False),
    AccountSpec("Auxiliary power systems", 0.45, 0.80, 0.8, False),
    AccountSpec("SCADA and communications", 0.55, 0.90, 1.0, False),
    AccountSpec("Energization and handover", 0.90, 1.00, 0.5, False, True),
)
SHAPES = ((2.0, 2.0), (2.0, 3.0), (3.0, 2.0))

# Accounts of the live project: the 10 core accounts plus these optional ones.
IN_FLIGHT_OPTIONAL = ("Control building", "Auxiliary power systems", "SCADA and communications")
# Per-account execution of the live project (productivity, start shift in months, stretch).
IN_FLIGHT_EXECUTION: dict[str, tuple[float, float, float]] = {
    CIVIL: (0.86, 1.0, 1.45),
    PROTECTION: (0.88, 0.5, 1.15),
}


@cache
def _beta_table(a: float, b: float) -> tuple[np.ndarray, np.ndarray]:
    x = np.linspace(0.0, 1.0, 4001)
    pdf = x ** (a - 1.0) * (1.0 - x) ** (b - 1.0)
    cdf = np.concatenate([[0.0], np.cumsum((pdf[1:] + pdf[:-1]) / 2.0)])
    return x, cdf / cdf[-1]


def beta_cdf(x: np.ndarray, a: float, b: float) -> np.ndarray:
    """Beta(a, b) CDF by trapezoid integration; exactly 0 below the window and 1 above."""
    xs, cs = _beta_table(a, b)
    return np.interp(np.clip(x, 0.0, 1.0), xs, cs)


def s_curve(budget: int, start: float, end: float, shape: tuple[float, float], months: int):
    """Cumulative whole-dollar value for months 1..``months``; the last value is the budget."""
    m = np.arange(1, months + 1, dtype=float)
    frac = beta_cdf((m - start) / (end - start), *shape)
    return np.rint(budget * frac).astype(np.int64)


def _monthly(cum: np.ndarray) -> np.ndarray:
    return np.diff(np.concatenate([[0], cum]))


@dataclass(frozen=True)
class _Execution:
    productivity: float
    shift: float
    stretch: float


def _simulate(
    rng: np.random.Generator,
    project_id: str,
    planned: int,
    specs: list[AccountSpec],
    delay: int,
    *,
    fixed: dict[str, _Execution] | None = None,
    horizon: int | None = None,
) -> tuple[Project, np.ndarray, np.ndarray, int]:
    """Simulate a project to completion; return it with full-length monthly EV and AC."""
    n = len(specs)
    scale = rng.uniform(0.6, 1.0) * 1_000_000
    pace = float(np.exp(rng.normal(0.0, 0.03)))
    budgets, shapes, runs = [], [], []
    for spec in specs:
        raw = spec.weight * scale * float(np.exp(rng.normal(0.0, 0.15)))
        budgets.append(int(round(min(max(raw, BUDGET_MIN), BUDGET_MAX), -3)))
        shapes.append(SHAPES[int(rng.integers(len(SHAPES)))])
        productivity = float(np.clip(rng.normal(0.98, 0.06), PRODUCTIVITY_MIN, PRODUCTIVITY_MAX))
        shift = float(np.clip(rng.normal(-0.25, 0.3), -1.0, 0.6))
        stretch = float(np.exp(rng.normal(0.0, 0.05))) * pace
        runs.append(_Execution(productivity, shift, stretch))
        if fixed and spec.name in fixed:
            runs[-1] = fixed[spec.name]

    span = planned + MAX_OVERRUN_MONTHS
    pv = np.zeros((n, planned), dtype=np.int64)
    ev = np.zeros((n, span), dtype=np.int64)
    ac = np.zeros((n, span), dtype=np.int64)
    for i, spec in enumerate(specs):
        start, end = spec.start * planned, spec.end * planned
        pv[i] = _monthly(s_curve(budgets[i], start, end, shapes[i], planned))
        run = runs[i]
        a_start = max(0.0, start + run.shift + (delay if spec.after_transformer else 0))
        a_end = a_start + (end - start) * run.stretch
        cum_ev = s_curve(budgets[i], a_start, a_end, shapes[i], span)
        cum_ac = np.rint(cum_ev / run.productivity).astype(np.int64)
        ev[i], ac[i] = _monthly(cum_ev), _monthly(cum_ac)

    bac = int(pv.sum())
    done = np.flatnonzero(np.cumsum(ev.sum(axis=0)) >= bac)
    actual = int(done[0]) + 1
    months = actual if horizon is None else horizon
    project = Project(
        project_id=project_id,
        planned_duration=planned,
        accounts=tuple(s.name for s in specs),
        pv=pv,
        ev=ev[:, :months],
        ac=ac[:, :months],
        status_month=horizon,
        actual_duration=actual if horizon is None else None,
        final_cost=int(ac[:, :actual].sum()) if horizon is None else None,
        transformer_delay=delay if horizon is None else None,
    )
    return project, ev[:, :actual], ac[:, :actual], actual


def _pick_specs(rng: np.random.Generator) -> list[AccountSpec]:
    optional = [s for s in SPECS if not s.core]
    extra = int(rng.integers(0, len(optional) + 1))
    chosen = {s.name for s in rng.permutation(np.array(optional, dtype=object))[:extra]}
    return [s for s in SPECS if s.core or s.name in chosen]


def generate(seed: int = 9) -> Dataset:
    """Build the full dataset for ``seed``; identical seeds give identical data."""
    root = np.random.SeedSequence(seed)
    streams = root.spawn(N_COMPLETED + 1)
    delayed = np.random.default_rng(streams[0]).permutation(N_COMPLETED)
    delayed = set(delayed[: round(DELAYED_SHARE * N_COMPLETED)].tolist())
    completed = []
    for k in range(N_COMPLETED):
        rng = np.random.default_rng(streams[k + 1])
        planned = int(rng.integers(14, 27))
        specs = _pick_specs(rng)
        delay = int(rng.integers(1, 5)) if k in delayed else 0
        project, _, _, _ = _simulate(rng, f"P{k + 1:02d}", planned, specs, delay)
        completed.append(project)

    rng = np.random.default_rng(root.spawn(1)[0])
    specs = [s for s in SPECS if s.core or s.name in IN_FLIGHT_OPTIONAL]
    fixed = {
        spec.name: _Execution(
            float(rng.uniform(1.02, 1.10)), float(rng.normal(0, 0.3)), IN_FLIGHT_PACE
        )
        for spec in specs
    }
    fixed.update({k: _Execution(*v) for k, v in IN_FLIGHT_EXECUTION.items()})
    live, ev_full, ac_full, actual = _simulate(
        rng,
        IN_FLIGHT_ID,
        IN_FLIGHT_PLANNED,
        specs,
        IN_FLIGHT_DELAY,
        fixed=fixed,
        horizon=IN_FLIGHT_MONTH,
    )
    truth = Truth(
        project_id=IN_FLIGHT_ID,
        actual_duration=actual,
        final_cost=int(ac_full.sum()),
        ev=ev_full[:, IN_FLIGHT_MONTH:],
        ac=ac_full[:, IN_FLIGHT_MONTH:],
    )
    return Dataset(tuple(completed), live, truth)
