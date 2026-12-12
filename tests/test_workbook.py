from __future__ import annotations

import re
from dataclasses import replace

import numpy as np
import pytest
from openpyxl import load_workbook

from earned_schedule_calc.cli import app
from earned_schedule_calc.dataset import write_dataset
from earned_schedule_calc.model import Dataset, Project
from earned_schedule_calc.reference import excel_round
from earned_schedule_calc.verify import formula_cells, verify_workbook
from earned_schedule_calc.workbook import SHEETS, VERIFIED_SHEETS, build_workbook, es_formula

from .conftest import plain

WHITELIST = {"SUM", "MIN", "MAX", "IF", "AND", "INDEX", "MATCH", "ROUND"}
FUNCTION = re.compile(r"([A-Z][A-Z0-9.]*)\(")


@pytest.fixture(scope="module")
def formulas_by_sheet(workbook_path):
    wb = load_workbook(workbook_path)
    return {
        ws.title: [
            (c.coordinate, c.value)
            for row in ws.iter_rows()
            for c in row
            if isinstance(c.value, str) and c.value.startswith("=")
        ]
        for ws in wb.worksheets
    }


def test_workbook_has_the_six_sheets(workbook_path):
    assert load_workbook(workbook_path).sheetnames == list(SHEETS)


def test_formula_cell_count_is_modest(formulas_by_sheet):
    total = sum(len(v) for v in formulas_by_sheet.values())
    assert 500 < total < 2000
    assert all(formulas_by_sheet[s] for s in (*VERIFIED_SHEETS, "Checks"))
    assert not formulas_by_sheet["Baseline"] and not formulas_by_sheet["Actuals"]


def test_only_whitelisted_functions_are_used(formulas_by_sheet):
    used = {
        fn
        for cells in formulas_by_sheet.values()
        for _, text in cells
        for fn in FUNCTION.findall(text)
    }
    assert used <= WHITELIST
    assert used == WHITELIST  # every whitelisted function is actually exercised


def test_match_is_approximate_and_es_uses_index(formulas_by_sheet):
    status = dict(formulas_by_sheet["Status"])
    assert re.fullmatch(r"=MATCH\(D\d+\+\$B\$2\*0\.0001,\$C\$7:\$C\$29,1\)-1", status["F20"])
    assert "INDEX(" in status["G20"]
    # MATCH appears in ES only to find the baseline completion month once EV reaches BAC
    assert status["G20"].count("MATCH(") == 1
    assert "MATCH(INDEX($B$7:$B$29,$B$2+1)-0.5+$B$2*0.0001,$C$7:$C$29,1)" in status["G20"]


def test_baseline_and_actuals_are_values_that_match_the_data(workbook_path, dataset):
    live = dataset.in_flight
    wb = load_workbook(workbook_path)
    base, act = wb["Baseline"], wb["Actuals"]
    n = len(live.accounts)
    assert base.cell(row=2, column=2).value == live.pv[0, 0]
    assert base.cell(row=n + 2, column=1).value == "Project total"
    assert [base.cell(row=n + 2, column=m + 2).value for m in range(22)] == list(
        live.pv.sum(axis=0)
    )
    assert act.cell(row=2, column=15).value == live.ev[0, 13]
    assert act.cell(row=2 * n + 5, column=2).value == live.ac[:, 0].sum()


def test_recalculated_workbook_equals_reference_in_every_formula_cell(
    workbook_path, dataset, recalculated
):
    built = build_workbook(dataset.in_flight)
    report = verify_workbook(workbook_path, dataset.in_flight, values=recalculated)
    assert report.compared == len(built.expected) > 900
    assert report.ok, [str(m) for m in report.mismatches[:5]]


def test_no_formula_cell_is_outside_the_reference(workbook_path, dataset):
    expected = build_workbook(dataset.in_flight).expected
    present = formula_cells(workbook_path)
    for sheet in (*VERIFIED_SHEETS, "Checks"):
        assert present[sheet] == {c for s, c in expected if s == sheet}, sheet


def test_no_cell_evaluates_to_an_excel_error(recalculated):
    errors = {k: v for k, v in recalculated.items() if isinstance(v, str) and v.startswith("#")}
    assert errors == {}


def test_status_row_for_the_status_month_matches_project_metrics(recalculated, dataset):
    m = dataset.in_flight.status(14)
    row = 7 + 14
    got = {col: recalculated[("STATUS", f"{col}{row}")] for col in "BDEGIKM"}
    assert got["B"] == m.pv and got["D"] == m.ev and got["E"] == m.ac
    assert got["G"] == pytest.approx(m.es, abs=1e-9)
    assert got["I"] == pytest.approx(m.spi_cost) and got["K"] == pytest.approx(m.cpi)
    assert got["M"] == pytest.approx(m.spi_t)


def test_forecast_sheet_gives_both_finish_months_and_eac(recalculated, dataset):
    m = dataset.in_flight.status(14)
    cell = lambda r: recalculated[("FORECAST", f"B{r}")]  # noqa: E731
    assert cell(14) == pytest.approx(m.finish_by_spi_cost)
    assert cell(15) == pytest.approx(m.finish_by_spi_t)
    assert cell(16) == round(m.finish_by_spi_cost, 1)
    assert cell(20) == pytest.approx(m.eac_cpi) and cell(21) == pytest.approx(m.eac_composite)
    assert cell(15) < cell(14)


def test_accounts_sheet_flags_civil_and_protection_and_control(recalculated, dataset):
    names = dataset.in_flight.accounts
    cost = {names[i] for i in range(len(names)) if recalculated[("ACCOUNTS", f"N{3 + i}")] == 1}
    assert cost == {"Civil", "Protection and control"}


def test_es_is_engine_independent_for_accounts_with_flat_cumulative_curves(recalculated, dataset):
    """Leading zeros and finished accounts give equal cumulative values; ES must still match."""
    live = dataset.in_flight
    seen_flat_start = seen_finished = False
    for i in range(len(live.accounts)):
        cum = live.account_cum_pv[i]
        m = live.account_status(i, 14)
        assert recalculated[("ACCOUNTS", f"I{3 + i}")] == pytest.approx(m.es, abs=1e-9)
        seen_flat_start |= cum[1] == 0
        seen_finished |= m.ev == m.bac
    assert seen_flat_start and seen_finished


def test_checks_sheet_reports_all_passing(recalculated):
    assert [recalculated[("CHECKS", f"G{r}")] for r in range(2, 9)] == [1.0] * 7


def test_verify_reports_a_tampered_value(workbook_path, dataset, recalculated):
    bad = dict(recalculated)
    bad[("STATUS", "G20")] += 0.01
    del bad[("FORECAST", "B15")]
    report = verify_workbook(workbook_path, dataset.in_flight, values=bad)
    assert not report.ok
    assert {(m.sheet, m.cell) for m in report.mismatches} == {
        ("Status", "G20"),
        ("Forecast", "B15"),
    }


def test_verify_catches_a_broken_checks_formula(workbook_path, dataset, recalculated):
    bad = dict(recalculated)
    bad[("CHECKS", "G8")] = 0.0
    bad[("CHECKS", "B5")] = 1.0
    report = verify_workbook(workbook_path, dataset.in_flight, values=bad)
    assert {(m.sheet, m.cell) for m in report.mismatches} == {("Checks", "G8"), ("Checks", "B5")}


def test_build_refuses_a_project_with_no_earned_value_to_forecast_from(dataset):
    live = dataset.in_flight
    idle = replace(live, ev=np.zeros_like(live.ev))
    with pytest.raises(ValueError, match="above zero"):
        build_workbook(idle)


def test_build_command_reports_the_same_refusal_without_a_traceback(tmp_path, runner, dataset):
    live = dataset.in_flight
    write_dataset(Dataset((), replace(live, ev=np.zeros_like(live.ev)), None), tmp_path / "idle")
    result = runner.invoke(
        app, ["build", "--data", str(tmp_path / "idle"), "--out", str(tmp_path / "x.xlsx")]
    )
    assert result.exit_code == 1
    assert "cannot build the workbook" in plain(result.output)
    assert not (tmp_path / "x.xlsx").exists()


def test_rounded_forecast_cells_use_excel_rounding(dataset):
    st = dataset.in_flight.status(14)
    built = build_workbook(dataset.in_flight)
    assert built.expected[("Forecast", "B16")] == excel_round(st.finish_by_spi_cost, 1)
    assert built.expected[("Forecast", "B17")] == excel_round(st.finish_by_spi_t, 1)


def test_verify_tolerance_is_one_millionth(workbook_path, dataset, recalculated):
    near = dict(recalculated)
    near[("STATUS", "M20")] += 5e-7
    assert verify_workbook(workbook_path, dataset.in_flight, values=near).ok
    near[("STATUS", "M20")] += 1e-6
    assert not verify_workbook(workbook_path, dataset.in_flight, values=near).ok


def test_build_requires_a_status_month(dataset):
    done = dataset.completed[0]
    with pytest.raises(ValueError, match="status month"):
        build_workbook(done)
    assert isinstance(done, Project)


def test_es_formula_text_for_row_and_column_ranges():
    col = es_formula("D9", "F9", "$B$7:$B$29", "$C$7:$C$29", "$B$2", "A9")
    row = es_formula(
        "D3", "H3", "$Q3:$AM3", "$AO3:$BK3", "Status!$B$2", "Status!$B$3", row_wise=True
    )
    assert "INDEX($B$7:$B$29,F9+1)" in col
    assert "INDEX($Q3:$AM3,1,H3+1)" in row
