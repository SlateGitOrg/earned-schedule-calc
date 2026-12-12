from __future__ import annotations

import math

import numpy as np
import pytest

from earned_schedule_calc import reference as ref

CUM = np.array([0, 100, 250, 450, 700, 900, 1000])


def test_earned_schedule_fixture_indices():
    m = ref.metrics_at(CUM, ev=600, ac=550, at=5)
    assert m.whole_months == 3
    assert m.es == pytest.approx(3.6)
    assert m.sv_t == pytest.approx(-1.4)
    assert m.spi_t == pytest.approx(0.72)
    assert m.finish_by_spi_t == pytest.approx(8.3333333, abs=1e-6)
    assert m.spi_cost == pytest.approx(600 / 900)
    assert m.finish_by_spi_cost == pytest.approx(9.0)
    assert m.sv == -300
    assert m.cv == 50


def test_zero_earned_value_gives_zero_schedule_when_the_baseline_starts_in_month_one():
    assert ref.earned_schedule(CUM, 0) == 0.0
    assert ref.earned_schedule(CUM, 0, at=4) == 0.0


def test_zero_earned_value_on_a_baseline_with_no_planned_value_in_month_one_is_not_zero():
    """Documented convention: min(AT, months with zero cumulative PV), not 0."""
    late = np.array([0, 0, 0, 100, 400])
    assert ref.earned_schedule(late, 0, at=1) == 1.0  # not yet due: on schedule
    assert ref.earned_schedule(late, 0, at=4) == 2.0  # due from month 3, earned nothing
    assert ref.earned_schedule(late, 0) == 2.0
    m = ref.metrics_at(late, ev=0, ac=0, at=4)
    assert m.es == 2.0 and m.spi_t == pytest.approx(0.5)


def test_excel_round_is_half_away_from_zero_unlike_python_round():
    assert round(2.25, 1) == 2.2  # banker's rounding on the binary value
    assert ref.excel_round(2.25, 1) == 2.3
    assert ref.excel_round(-2.25, 1) == -2.3
    assert ref.excel_round(0.35, 1) == 0.4  # 0.35 is 0.34999... in binary
    assert ref.excel_round(29.0909, 1) == 29.1
    assert ref.excel_round(2.5) == 3.0


def test_ev_below_first_month_interpolates_from_zero():
    assert ref.earned_schedule(CUM, 50) == pytest.approx(0.5)
    assert ref.earned_schedule(CUM, 99) == pytest.approx(0.99)


def test_ev_at_month_boundary_is_that_month():
    assert ref.earned_schedule(CUM, 450) == pytest.approx(3.0)


def test_ev_equal_to_bac_gives_planned_duration():
    assert ref.earned_schedule(CUM, 1000) == 6.0
    assert ref.earned_schedule(CUM, 1250) == 6.0


def test_flat_interval_does_not_divide_by_zero():
    flat = np.array([0, 100, 100, 100, 200])
    assert ref.earned_schedule(flat, 100) == pytest.approx(3.0)  # last month at or below EV
    assert ref.earned_schedule(flat, 150) == pytest.approx(3.5)
    assert ref.earned_schedule(flat, 99) == pytest.approx(0.99)


def test_whole_months_picks_the_last_of_equal_values():
    assert ref.whole_months(np.array([0, 0, 0, 5, 5, 9]), 0) == 2
    assert ref.whole_months(np.array([0, 0, 0, 5, 5, 9]), 5) == 4


def test_unstarted_account_schedule_is_capped_at_the_status_month():
    late_start = np.array([0, 0, 0, 0, 0, 10, 40, 100])
    assert ref.earned_schedule(late_start, 0, at=3) == 3.0  # nothing was due yet: on time
    assert ref.earned_schedule(late_start, 0, at=7) == 4.0  # due from month 5, earned nothing
    assert ref.earned_schedule(late_start, 5, at=7) == pytest.approx(4.5)


def test_cost_and_dollar_schedule_indices_default_to_one_without_denominator():
    assert ref.cost_performance(10, 0) == 1.0
    assert ref.schedule_performance_cost(0, 0) == 1.0
    assert ref.cost_performance(90, 100) == pytest.approx(0.9)


def test_tcpi_cases():
    assert ref.tcpi(1000, 400, 500) == pytest.approx(600 / 500)
    assert ref.tcpi(1000, 1000, 950) == 0.0  # nothing left to do
    assert ref.tcpi(1000, 600, 1000) == ref.TCPI_CAP  # work left, budget gone
    assert ref.tcpi(1000, 600, 1200) == ref.TCPI_CAP
    assert ref.tcpi(1000, 100, 0) == pytest.approx(0.9)


def test_eac_variants():
    assert ref.eac_cpi(1000, 0.8) == pytest.approx(1250)
    assert ref.eac_composite(1000, 400, 500, 0.8, 0.9) == pytest.approx(500 + 600 / 0.72)
    assert ref.eac_composite(1000, 0, 0, 1.0, 0.0) == 1000  # undefined factor treated as 1


def test_late_project_dollar_index_returns_to_one_while_time_index_does_not():
    cum_pv = np.array([0, 100, 400, 800, 1000])
    # the job needs a sixth month: it earns 900 in month 4 and the last 100 in month 6
    at_four = ref.metrics_at(cum_pv, ev=900, ac=900, at=4)
    assert at_four.spi_cost == pytest.approx(0.9)
    at_six = ref.metrics_at(cum_pv, ev=1000, ac=1000, at=6)
    assert at_six.spi_cost == 1.0
    assert at_six.es == 4.0
    assert at_six.spi_t == pytest.approx(4 / 6)
    assert math.isclose(at_six.finish_by_spi_t, 6.0)


def test_cumulative_prepends_month_zero():
    out = ref.cumulative(np.array([[1, 2, 3], [4, 5, 6]]))
    assert out.tolist() == [[0, 1, 3, 6], [0, 4, 9, 15]]


def test_es_at_full_bac_is_the_baseline_completion_month_not_the_planned_duration():
    cum = np.array([0, 100, 300, 300, 300, 300, 300], dtype=float)  # finishes in month 2, PD 6
    assert ref.earned_schedule(cum, 300.0, at=5) == 2.0
    assert ref.earned_schedule(cum, 150.0, at=5) == pytest.approx(1.25)
    full = np.array([0, 100, 250, 450, 700, 900, 1000], dtype=float)
    assert ref.earned_schedule(full, 1000.0, at=9) == 6.0
