"""Reading and writing a dataset as CSV files plus a separate hidden-truth JSON file.

Layout of a dataset directory::

    projects.csv       one row per project (completed and live)
    baseline.csv       monthly planned value per project, account and month
    actuals.csv        monthly earned value and actual cost (to completion, or to date)
    hidden_truth.json  the live project's remaining months and final outcome
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from earned_schedule_calc.model import Dataset, Project, Truth

PROJECTS_FILE = "projects.csv"
BASELINE_FILE = "baseline.csv"
ACTUALS_FILE = "actuals.csv"
TRUTH_FILE = "hidden_truth.json"


def write_dataset(dataset: Dataset, directory: str | Path) -> None:
    out = Path(directory)
    out.mkdir(parents=True, exist_ok=True)
    projects = (*dataset.completed, dataset.in_flight)

    meta = pd.DataFrame(
        {
            "project_id": [p.project_id for p in projects],
            "kind": ["completed" if p.status_month is None else "in_flight" for p in projects],
            "planned_duration": [p.planned_duration for p in projects],
            "bac": [p.bac for p in projects],
            "status_month": [p.status_month for p in projects],
            "actual_duration": [p.actual_duration for p in projects],
            "final_cost": [p.final_cost for p in projects],
            "transformer_delay": [p.transformer_delay for p in projects],
        }
    )
    for column in ("status_month", "actual_duration", "final_cost", "transformer_delay"):
        meta[column] = meta[column].astype("Int64")
    meta.to_csv(out / PROJECTS_FILE, index=False)

    baseline, actuals = [], []
    for p in projects:
        for i, account in enumerate(p.accounts):
            baseline += [(p.project_id, account, m + 1, int(v)) for m, v in enumerate(p.pv[i])]
            actuals += [
                (p.project_id, account, m + 1, int(p.ev[i, m]), int(p.ac[i, m]))
                for m in range(p.months_reported)
            ]
    pd.DataFrame(baseline, columns=["project_id", "account", "month", "pv"]).to_csv(
        out / BASELINE_FILE, index=False
    )
    pd.DataFrame(actuals, columns=["project_id", "account", "month", "ev", "ac"]).to_csv(
        out / ACTUALS_FILE, index=False
    )

    if dataset.truth is not None:
        t = dataset.truth
        payload = {
            "project_id": t.project_id,
            "actual_duration": t.actual_duration,
            "final_cost": t.final_cost,
            "first_month": dataset.in_flight.months_reported + 1,
            "accounts": list(dataset.in_flight.accounts),
            "ev": t.ev.tolist(),
            "ac": t.ac.tolist(),
        }
        (out / TRUTH_FILE).write_text(json.dumps(payload, indent=1) + "\n")


def _optional_int(value: object) -> int | None:
    return None if pd.isna(value) else int(value)  # type: ignore[arg-type]


def _grid(frame: pd.DataFrame, value: str) -> np.ndarray:
    """Rows are accounts in file order, columns are months."""
    return (
        frame.pivot(index="account", columns="month", values=value)
        .loc[list(dict.fromkeys(frame["account"]))]
        .to_numpy(dtype=np.int64)
    )


def load_dataset(directory: str | Path, *, with_truth: bool = True) -> Dataset:
    src = Path(directory)
    meta = pd.read_csv(src / PROJECTS_FILE)
    baseline = pd.read_csv(src / BASELINE_FILE)
    actuals = pd.read_csv(src / ACTUALS_FILE)
    base_groups = {k: g for k, g in baseline.groupby("project_id", sort=False)}
    act_groups = {k: g for k, g in actuals.groupby("project_id", sort=False)}

    completed: list[Project] = []
    in_flight: Project | None = None
    for row in meta.itertuples(index=False):
        base, act = base_groups[row.project_id], act_groups[row.project_id]
        project = Project(
            project_id=row.project_id,
            planned_duration=int(row.planned_duration),
            accounts=tuple(dict.fromkeys(base["account"])),
            pv=_grid(base, "pv"),
            ev=_grid(act, "ev"),
            ac=_grid(act, "ac"),
            status_month=_optional_int(row.status_month),
            actual_duration=_optional_int(row.actual_duration),
            final_cost=_optional_int(row.final_cost),
            transformer_delay=_optional_int(row.transformer_delay),
        )
        if row.kind == "in_flight":
            in_flight = project
        else:
            completed.append(project)
    if in_flight is None:
        raise ValueError(f"{src / PROJECTS_FILE} has no in_flight project")

    truth = None
    truth_path = src / TRUTH_FILE
    if with_truth and truth_path.exists():
        raw = json.loads(truth_path.read_text())
        truth = Truth(
            project_id=raw["project_id"],
            actual_duration=int(raw["actual_duration"]),
            final_cost=int(raw["final_cost"]),
            ev=np.array(raw["ev"], dtype=np.int64),
            ac=np.array(raw["ac"], dtype=np.int64),
        )
    return Dataset(tuple(completed), in_flight, truth)
