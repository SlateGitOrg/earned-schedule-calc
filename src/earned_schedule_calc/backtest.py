"""Checkpoint backtest of duration and cost forecasts on completed projects."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from earned_schedule_calc.model import Dataset, Project, Truth

CHECKPOINTS = (0.25, 0.50, 0.75, 0.90)
DURATION_METHODS = {"PD / SPI($)": "finish_by_spi_cost", "PD / SPI(t)": "finish_by_spi_t"}
COST_METHODS = {"EAC_CPI": "eac_cpi", "EAC_composite": "eac_composite"}
DETAIL_COLUMNS = [
    "project_id",
    "checkpoint",
    "month",
    "target",
    "method",
    "forecast",
    "actual",
    "error_pct",
]
SUMMARY_COLUMNS = ["checkpoint", "target", "method", "n", "mape_pct", "bias_pct"]


def checkpoint_month(project: Project, fraction: float) -> int:
    """First month whose cumulative EV is at least ``fraction`` of BAC."""
    reached = np.flatnonzero(project.cum_ev[1:] >= fraction * project.bac)
    return int(reached[0]) + 1


def detail(projects: tuple[Project, ...]) -> pd.DataFrame:
    """One row per project, checkpoint, target and method with the signed percent error."""
    rows = []
    for project in projects:
        assert project.actual_duration is not None and project.final_cost is not None
        targets = (
            ("duration", DURATION_METHODS, project.actual_duration),
            ("cost", COST_METHODS, project.final_cost),
        )
        for fraction in CHECKPOINTS:
            month = checkpoint_month(project, fraction)
            status = project.status(month)
            for target, methods, actual in targets:
                for method, attr in methods.items():
                    forecast = float(getattr(status, attr))
                    error = 100.0 * (forecast - actual) / actual
                    rows.append(
                        (
                            project.project_id,
                            fraction,
                            month,
                            target,
                            method,
                            forecast,
                            float(actual),
                            error,
                        )
                    )
    return pd.DataFrame(rows, columns=DETAIL_COLUMNS)


def summarize(rows: pd.DataFrame) -> pd.DataFrame:
    """MAPE and signed bias (both in percent) per checkpoint, target and method."""
    keys = ["checkpoint", "target", "method"]
    out = (
        rows.assign(abs_error_pct=rows["error_pct"].abs())
        .groupby(keys, sort=False)
        .agg(
            n=("error_pct", "size"),
            mape_pct=("abs_error_pct", "mean"),
            bias_pct=("error_pct", "mean"),
        )
        .reset_index()
    )
    out["_t"] = out["target"].map({"duration": 0, "cost": 1})
    out = out.sort_values(["checkpoint", "_t", "method"], kind="stable").drop(columns="_t")
    return out.reset_index(drop=True)[SUMMARY_COLUMNS]


def run_backtest(dataset: Dataset) -> tuple[pd.DataFrame, pd.DataFrame]:
    rows = detail(dataset.completed)
    return rows, summarize(rows)


@dataclass(frozen=True)
class LiveScore:
    """The live job's finish forecasts scored against its hidden outcome."""

    actual_duration: int
    finish_by_spi_cost: float
    finish_by_spi_t: float

    @property
    def error_spi_cost(self) -> float:
        return self.finish_by_spi_cost - self.actual_duration

    @property
    def error_spi_t(self) -> float:
        return self.finish_by_spi_t - self.actual_duration


def score_live(project: Project, truth: Truth) -> LiveScore:
    assert project.status_month is not None
    status = project.status(project.status_month)
    return LiveScore(truth.actual_duration, status.finish_by_spi_cost, status.finish_by_spi_t)


def format_summary(summary: pd.DataFrame) -> str:
    lines = [f"{'Checkpoint':<11}{'Target':<10}{'Method':<15}{'n':>3}{'MAPE %':>9}{'Bias %':>9}"]
    for r in summary.itertuples(index=False):
        lines.append(
            f"{r.checkpoint:<11.0%}{r.target:<10}{r.method:<15}{r.n:>3}"
            f"{r.mape_pct:>9.2f}{r.bias_pct:>+9.2f}"
        )
    return "\n".join(lines)
