from __future__ import annotations

import numpy as np

from earned_schedule_calc import generator as gen
from earned_schedule_calc.dataset import load_dataset, write_dataset


def test_same_seed_gives_identical_data_and_other_seed_differs():
    a, b, c = gen.generate(9), gen.generate(9), gen.generate(10)
    for x, y in zip(a.completed, b.completed, strict=True):
        assert np.array_equal(x.pv, y.pv) and np.array_equal(x.ev, y.ev)
        assert np.array_equal(x.ac, y.ac)
    assert np.array_equal(a.truth.ev, b.truth.ev)
    assert not np.array_equal(a.completed[0].pv, c.completed[0].pv)


def test_completed_projects_have_documented_shape(dataset):
    assert len(dataset.completed) == 36
    for p in dataset.completed:
        assert 14 <= p.planned_duration <= 26
        assert 10 <= len(p.accounts) <= 16
        budgets = p.pv.sum(axis=1)
        assert budgets.min() >= 200_000 and budgets.max() <= 4_000_000
        assert p.pv.shape == (len(p.accounts), p.planned_duration)
        assert p.months_reported == p.actual_duration


def test_account_productivity_stays_inside_documented_band(dataset):
    for p in dataset.completed:
        cpi = p.ev.sum(axis=1) / p.ac.sum(axis=1)
        assert cpi.min() >= 0.85 - 1e-4 and cpi.max() <= 1.10 + 1e-4


def test_baselines_are_s_curves():
    p = gen.generate(9).completed[0]
    monthly = p.pv.sum(axis=0)
    peak = int(np.argmax(monthly))
    assert 0 < peak < p.planned_duration - 1  # slow start, fast middle, slow finish
    assert monthly[0] < monthly[peak] and monthly[-1] < monthly[peak]


def test_forty_percent_of_projects_carry_a_transformer_delay_of_one_to_four_months(dataset):
    delays = [p.transformer_delay for p in dataset.completed]
    delayed = [d for d in delays if d]
    assert len(delayed) == round(0.4 * 36) == 14
    assert set(delayed) <= {1, 2, 3, 4}
    assert len(set(delayed)) >= 3


def test_every_delayed_project_finishes_late(dataset):
    for p in dataset.completed:
        if p.transformer_delay:
            assert p.actual_duration > p.planned_duration, p.project_id


def test_completion_month_is_the_first_month_with_full_earned_value(dataset):
    for p in dataset.completed:
        cum = p.cum_ev
        assert cum[p.actual_duration] == p.bac
        assert cum[p.actual_duration - 1] < p.bac
        assert p.final_cost == p.ac.sum()


def test_live_project_setup_and_hidden_truth(dataset):
    live, truth = dataset.in_flight, dataset.truth
    assert (live.planned_duration, live.status_month) == (22, 14)
    assert live.months_reported == 14 and live.actual_duration is None
    assert live.final_cost is None and live.transformer_delay is None
    assert truth.ev.shape[1] == truth.actual_duration - 14
    full_ev = np.concatenate([live.ev, truth.ev], axis=1).sum()
    assert full_ev == live.bac
    assert truth.final_cost == live.ac.sum() + truth.ac.sum()
    assert truth.actual_duration > live.planned_duration


def test_dataset_round_trips_through_csv(tmp_path):
    original = gen.generate(3)
    write_dataset(original, tmp_path)
    loaded = load_dataset(tmp_path)
    assert len(loaded.completed) == 36
    for x, y in zip(
        (*original.completed, original.in_flight),
        (*loaded.completed, loaded.in_flight),
        strict=True,
    ):
        assert x.accounts == y.accounts
        assert np.array_equal(x.pv, y.pv) and np.array_equal(x.ev, y.ev)
        assert np.array_equal(x.ac, y.ac)
        assert (x.actual_duration, x.final_cost) == (y.actual_duration, y.final_cost)
    assert loaded.truth.actual_duration == original.truth.actual_duration
    assert np.array_equal(loaded.truth.ev, original.truth.ev)


def test_hidden_truth_is_not_in_the_csv_files_and_can_be_left_unloaded(tmp_path):
    ds = gen.generate(9)
    write_dataset(ds, tmp_path)
    assert load_dataset(tmp_path, with_truth=False).truth is None
    live_rows = [
        line for line in (tmp_path / "projects.csv").read_text().splitlines() if "LIVE-01" in line
    ]
    assert live_rows and live_rows[0].endswith(",,,"), live_rows
    actuals = (tmp_path / "actuals.csv").read_text().splitlines()
    live_months = {int(r.split(",")[2]) for r in actuals if r.startswith("LIVE-01")}
    assert live_months == set(range(1, 15))
