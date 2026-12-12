"""Plain data containers for baselines, actuals and the hidden outcome of the live job."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from earned_schedule_calc.reference import Metrics, cumulative, metrics_at


@dataclass(frozen=True)
class Project:
    """One job: monthly planned value, earned value and actual cost per control account.

    ``pv`` has ``planned_duration`` columns. ``ev`` and ``ac`` have one column per month
    reported: to completion for a finished job, to ``status_month`` for the live one.
    """

    project_id: str
    planned_duration: int
    accounts: tuple[str, ...]
    pv: np.ndarray
    ev: np.ndarray
    ac: np.ndarray
    status_month: int | None = None
    actual_duration: int | None = None
    final_cost: int | None = None
    transformer_delay: int | None = None

    @property
    def months_reported(self) -> int:
        return int(self.ev.shape[1])

    @property
    def bac(self) -> int:
        return int(self.pv.sum())

    @property
    def cum_pv(self) -> np.ndarray:
        """Project cumulative PV, months 0..PD."""
        return cumulative(self.pv.sum(axis=0))

    @property
    def account_cum_pv(self) -> np.ndarray:
        """Per-account cumulative PV, shape (accounts, PD + 1)."""
        return cumulative(self.pv)

    @property
    def cum_ev(self) -> np.ndarray:
        return cumulative(self.ev.sum(axis=0))

    @property
    def cum_ac(self) -> np.ndarray:
        return cumulative(self.ac.sum(axis=0))

    def status(self, month: int) -> Metrics:
        """Project metrics at ``month`` (1 <= month <= months reported)."""
        return metrics_at(self.cum_pv, self.cum_ev[month], self.cum_ac[month], month)

    def account_status(self, index: int, month: int) -> Metrics:
        ev = float(self.ev[index, :month].sum())
        ac = float(self.ac[index, :month].sum())
        return metrics_at(self.account_cum_pv[index], ev, ac, month)


@dataclass(frozen=True)
class Truth:
    """What actually happened to the live job after its status month."""

    project_id: str
    actual_duration: int
    final_cost: int
    ev: np.ndarray
    ac: np.ndarray


@dataclass(frozen=True)
class Dataset:
    completed: tuple[Project, ...]
    in_flight: Project
    truth: Truth | None
