"""The claims the project makes about earned schedule, checked on the seed-9 data."""

from __future__ import annotations

import numpy as np
import pytest

from earned_schedule_calc import backtest as bt
from earned_schedule_calc.generator import generate
from earned_schedule_calc.reference import cost_flag, schedule_flag
from earned_schedule_calc.report import flagged_accounts

SEEDS = (
    9,
    10,
)  # the generator was tuned on seed 9; seed 10 checks the claims were not fitted to it


@pytest.fixture(scope="module", params=SEEDS, ids=[f"seed{s}" for s in SEEDS])
def seeded(request):
    return generate(request.param)


@pytest.fixture(scope="module")
def seeded_backtest(seeded):
    return bt.run_backtest(seeded)


def late_projects(dataset):
    return [p for p in dataset.completed if p.actual_duration > p.planned_duration]


def test_there_are_late_projects_to_test_against(seeded):
    assert len(late_projects(seeded)) >= 14


def test_dollar_index_is_one_and_time_index_is_planned_over_actual_at_completion(seeded):
    for p in late_projects(seeded):
        done = p.status(p.actual_duration)
        assert done.spi_cost == pytest.approx(1.0, abs=1e-9), p.project_id
        assert done.spi_t == pytest.approx(p.planned_duration / p.actual_duration, abs=1e-9)
        assert done.es == p.planned_duration
        assert done.spi_t < 1.0


def test_on_average_the_dollar_gap_closes_by_completion_but_the_time_gap_stays_open(seeded):
    late = late_projects(seeded)
    dollar_mid = np.mean([abs(1 - p.status(bt.checkpoint_month(p, 0.75)).spi_cost) for p in late])
    time_mid = np.mean([abs(1 - p.status(bt.checkpoint_month(p, 0.75)).spi_t) for p in late])
    time_end = np.mean([abs(1 - p.status(p.actual_duration).spi_t) for p in late])
    dollar_end = np.mean([abs(1 - p.status(p.actual_duration).spi_cost) for p in late])
    assert dollar_mid > 0.03  # visibly off the 75% mark ...
    assert dollar_end < 1e-9  # ... then forced to exactly 1.0
    assert time_end > 0.08  # while the time index ends 8 percent or more off ...
    assert time_end >= time_mid  # ... no closer to 1.0 than it was at 75% earned
    assert time_end > dollar_mid  # and above the dollar gap at 75%


@pytest.fixture(scope="module")
def backtest_tables(dataset):
    return bt.run_backtest(dataset)


@pytest.mark.parametrize("checkpoint", [0.75, 0.90])
def test_time_index_forecasts_duration_better_late_and_dollar_index_under_forecasts(
    seeded_backtest, checkpoint
):
    _, summary = seeded_backtest
    rows = summary[(summary.checkpoint == checkpoint) & (summary.target == "duration")]
    by_method = rows.set_index("method")
    assert by_method.loc["PD / SPI(t)", "mape_pct"] < by_method.loc["PD / SPI($)", "mape_pct"]
    assert by_method.loc["PD / SPI($)", "bias_pct"] < 0


@pytest.mark.parametrize("method", ["PD / SPI($)", "PD / SPI(t)"])
def test_duration_forecasts_have_negative_bias_at_every_checkpoint(seeded_backtest, method):
    _, summary = seeded_backtest
    rows = summary[(summary.target == "duration") & (summary.method == method)]
    assert len(rows) == 4
    assert (rows.bias_pct < 0).all()


def test_dollar_index_bias_at_half_complete_is_close_to_zero(seeded_backtest):
    """README: about -0.01 percent on seed 9, within a percent on other seeds."""
    _, summary = seeded_backtest
    row = summary[
        (summary.checkpoint == 0.50)
        & (summary.target == "duration")
        & (summary.method == "PD / SPI($)")
    ]
    assert abs(float(row.bias_pct.iloc[0])) < 1.5


def test_backtest_covers_every_project_checkpoint_target_and_method(backtest_tables):
    detail, summary = backtest_tables
    assert len(detail) == 36 * 4 * 4
    assert len(summary) == 4 * 4
    assert set(summary.n) == {36}
    assert list(summary.columns) == bt.SUMMARY_COLUMNS


def test_checkpoint_months_increase_with_percent_complete(dataset):
    for p in dataset.completed:
        months = [bt.checkpoint_month(p, f) for f in bt.CHECKPOINTS]
        assert months == sorted(months) and len(set(months)) == 4
        for f, m in zip(bt.CHECKPOINTS, months, strict=True):
            assert p.cum_ev[m] >= f * p.bac > p.cum_ev[m - 1]


def test_cost_forecasts_get_better_as_the_job_progresses(backtest_tables):
    _, summary = backtest_tables
    cpi = summary[(summary.method == "EAC_CPI")].set_index("checkpoint")["mape_pct"]
    assert cpi.loc[0.90] < cpi.loc[0.75] < cpi.loc[0.50] < cpi.loc[0.25]


def test_summary_arithmetic_on_a_hand_made_table():
    import pandas as pd

    rows = pd.DataFrame(
        {
            "checkpoint": [0.5] * 4,
            "target": ["duration"] * 4,
            "method": ["PD / SPI($)", "PD / SPI($)", "PD / SPI(t)", "PD / SPI(t)"],
            "error_pct": [-10.0, 2.0, 1.0, -1.0],
        }
    )
    out = bt.summarize(rows).set_index("method")
    assert out.loc["PD / SPI($)", "mape_pct"] == 6.0
    assert out.loc["PD / SPI($)", "bias_pct"] == -4.0
    assert out.loc["PD / SPI(t)", "mape_pct"] == 1.0
    assert out.loc["PD / SPI(t)", "bias_pct"] == 0.0


def test_live_project_time_forecast_beats_dollar_forecast_against_hidden_finish(seeded):
    score = bt.score_live(seeded.in_flight, seeded.truth)
    assert score.actual_duration == seeded.truth.actual_duration
    assert abs(score.error_spi_t) < abs(score.error_spi_cost)
    live = seeded.in_flight.status(14)
    assert score.finish_by_spi_t == pytest.approx(live.finish_by_spi_t)


def test_cost_flag_accounts_are_exactly_civil_and_protection_and_control(seeded):
    live = seeded.in_flight
    flagged = {
        name for i, name in enumerate(live.accounts) if cost_flag(live.account_status(i, 14))
    }
    assert flagged == {"Civil", "Protection and control"}


def test_flagged_accounts_report_includes_schedule_flags(seeded):
    names = [name for name, _ in flagged_accounts(seeded.in_flight, 14)]
    assert "Civil" in names and "Protection and control" in names
    assert "Transformer installation" in names  # SPI(t) below 0.90, not a cost flag


def test_account_pv_ev_ac_sum_to_project_totals_every_month(dataset):
    for p in (*dataset.completed, dataset.in_flight):
        assert np.array_equal(p.account_cum_pv.sum(axis=0), p.cum_pv)
        assert np.array_equal(np.cumsum(p.ev, axis=1).sum(axis=0), p.cum_ev[1:])
        assert np.array_equal(np.cumsum(p.ac, axis=1).sum(axis=0), p.cum_ac[1:])
        for m in range(1, p.months_reported + 1):
            assert sum(float(p.ev[i, :m].sum()) for i in range(len(p.accounts))) == p.cum_ev[m]


def test_finished_account_earned_schedule_stops_at_its_own_baseline_completion(dataset):
    live = dataset.in_flight
    at = live.status_month
    finished = 0
    for i in range(len(live.accounts)):
        m = live.account_status(i, at)
        if m.ev < m.bac:
            continue
        finished += 1
        completion = int(np.argmax(live.account_cum_pv[i] >= m.bac))
        assert m.es == completion
        assert m.es < live.planned_duration
        assert m.es <= at
        assert not schedule_flag(m)  # nothing open to be late on
    assert finished >= 3


def test_composite_cost_forecast_has_more_error_than_cpi_at_every_checkpoint(backtest_tables):
    _, summary = backtest_tables
    mape = summary[summary.target == "cost"].pivot(
        index="checkpoint", columns="method", values="mape_pct"
    )
    assert (mape["EAC_composite"] > mape["EAC_CPI"]).all()


def test_live_project_is_about_half_earned_so_the_dollar_index_has_not_recovered(dataset):
    live = dataset.in_flight.status(14)
    assert 0.5 < live.ev / live.bac < 0.6
    assert live.spi_cost < 0.8
