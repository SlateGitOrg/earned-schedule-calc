from __future__ import annotations

import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from earned_schedule_calc.cli import app
from earned_schedule_calc.dataset import load_dataset
from earned_schedule_calc.model import Dataset
from earned_schedule_calc.recalc import Values, recalculate

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def plain(text: str) -> str:
    """Strip ANSI codes and collapse whitespace so assertions hold on any terminal."""
    return " ".join(ANSI.sub("", text).split())


@pytest.fixture(scope="session")
def runner() -> CliRunner:
    return CliRunner()


@pytest.fixture(scope="session")
def workdir(tmp_path_factory: pytest.TempPathFactory, runner: CliRunner) -> Path:
    """A directory holding the seed-9 dataset and the workbook built from it by the CLI."""
    root = tmp_path_factory.mktemp("earned_schedule_calc")
    for args in (
        ["generate", "--seed", "9", "--out", str(root / "data")],
        ["build", "--data", str(root / "data"), "--out", str(root / "status.xlsx")],
    ):
        result = runner.invoke(app, args)
        assert result.exit_code == 0, result.output
    return root


@pytest.fixture(scope="session")
def dataset(workdir: Path) -> Dataset:
    return load_dataset(workdir / "data")


@pytest.fixture(scope="session")
def workbook_path(workdir: Path) -> Path:
    return workdir / "status.xlsx"


@pytest.fixture(scope="session")
def recalculated(workbook_path: Path) -> Values:
    """The compiled model, solved once for the whole session."""
    return recalculate(workbook_path)
