from __future__ import annotations

import pandas as pd
import pytest

from earned_schedule_calc import verify as verify_module
from earned_schedule_calc.cli import app
from earned_schedule_calc.workbook import build_workbook

from .conftest import plain


def run(runner, *args):
    result = runner.invoke(app, [str(a) for a in args])
    return result, plain(result.output)


def test_help_lists_the_five_commands(runner):
    result, text = run(runner, "--help")
    assert result.exit_code == 0
    for command in ("generate", "build", "verify", "status", "backtest"):
        assert command in text


def test_generate_reports_counts(runner, tmp_path):
    result, text = run(runner, "generate", "--seed", "9", "--out", tmp_path / "d")
    assert result.exit_code == 0, text
    assert "36 completed projects" in text and "LIVE-01" in text
    assert {p.name for p in (tmp_path / "d").iterdir()} == {
        "projects.csv",
        "baseline.csv",
        "actuals.csv",
        "hidden_truth.json",
    }


def test_status_prints_summary_and_flagged_accounts_without_the_hidden_outcome(runner, workdir):
    result, text = run(runner, "status", "--data", workdir / "data")
    assert result.exit_code == 0, text
    assert "planned 22 months, status month 14" in text
    for label in ("BAC", "PV", "EV", "AC", "CPI", "SPI($)", "ES (months)", "SPI(t)"):
        assert label in text
    assert "Finish by PD / SPI($)" in text and "Finish by PD / SPI(t)" in text
    assert "EAC_CPI" in text and "EAC_composite" in text
    assert "Civil" in text and "Protection and control" in text
    assert "hidden" not in text.lower()


def test_status_works_without_the_truth_file(runner, workdir, tmp_path):
    import shutil

    shutil.copytree(workdir / "data", tmp_path / "d")
    (tmp_path / "d" / "hidden_truth.json").unlink()
    result, _ = run(runner, "status", "--data", tmp_path / "d")
    assert result.exit_code == 0


def test_backtest_writes_summary_and_detail_csv_and_scores_the_live_project(
    runner, workdir, tmp_path
):
    out = tmp_path / "backtest.csv"
    result, text = run(runner, "backtest", "--data", workdir / "data", "--out", out)
    assert result.exit_code == 0, text
    summary = pd.read_csv(out)
    assert list(summary.columns) == ["checkpoint", "target", "method", "n", "mape_pct", "bias_pct"]
    assert len(summary) == 16
    detail = pd.read_csv(tmp_path / "backtest_detail.csv")
    assert len(detail) == 36 * 16
    assert "PD / SPI(t)" in text and "EAC_composite" in text
    assert "scored against its hidden outcome" in text


def test_build_writes_a_workbook_and_counts_formula_cells(runner, workdir, tmp_path, dataset):
    out = tmp_path / "sub" / "w.xlsx"
    result, text = run(runner, "build", "--data", workdir / "data", "--out", out)
    assert result.exit_code == 0 and out.exists()
    assert f"{len(build_workbook(dataset.in_flight).expected)} formula cells" in text


def test_verify_fails_cleanly_when_the_workbook_is_missing(runner, workdir, tmp_path):
    result, text = run(runner, "verify", tmp_path / "nope.xlsx", "--data", workdir / "data")
    assert result.exit_code == 2
    assert "run build first" in text


def test_verify_exit_codes_follow_the_comparison(
    runner, workdir, workbook_path, recalculated, monkeypatch
):
    monkeypatch.setattr(verify_module, "recalculate", lambda path: dict(recalculated))
    result, text = run(runner, "verify", workbook_path, "--data", workdir / "data")
    assert result.exit_code == 0, text
    assert "OK:" in text and "match the reference within 1e-6" in text

    tampered = dict(recalculated)
    tampered[("ACCOUNTS", "I3")] += 0.5
    monkeypatch.setattr(verify_module, "recalculate", lambda path: tampered)
    result, text = run(runner, "verify", workbook_path, "--data", workdir / "data")
    assert result.exit_code == 1
    assert "FAIL: 1 of" in text and "Accounts!I3" in text


@pytest.mark.parametrize("command", ["status", "backtest", "build"])
def test_commands_fail_without_a_dataset(runner, tmp_path, command):
    result = runner.invoke(app, [command, "--data", str(tmp_path / "missing")])
    assert result.exit_code != 0
