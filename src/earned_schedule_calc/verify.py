"""Compare a recalculated workbook with the Python reference, formula cell by formula cell."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from openpyxl import load_workbook

from earned_schedule_calc.model import Project
from earned_schedule_calc.recalc import Values, recalculate
from earned_schedule_calc.workbook import VERIFIED_SHEETS, build_workbook

TOLERANCE = 1e-6
ERROR_PREFIX = "#"


@dataclass
class Mismatch:
    sheet: str
    cell: str
    expected: float | None
    actual: float | str | None

    def __str__(self) -> str:
        return f"{self.sheet}!{self.cell}: expected {self.expected}, got {self.actual}"


@dataclass
class VerifyReport:
    compared: int = 0
    mismatches: list[Mismatch] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.mismatches


def formula_cells(path: str | Path) -> dict[str, set[str]]:
    """Coordinates of every formula cell per sheet of the saved workbook."""
    wb = load_workbook(path)
    return {
        ws.title: {
            c.coordinate
            for row in ws.iter_rows()
            for c in row
            if isinstance(c.value, str) and c.value.startswith("=")
        }
        for ws in wb.worksheets
    }


def verify_workbook(
    path: str | Path, project: Project, values: Values | None = None
) -> VerifyReport:
    """Recalculate ``path`` and compare it with the reference values for ``project``.

    Every formula cell of Status, Accounts, Forecast and Checks must be one the reference expects
    and must match it within 1e-6; a formula cell the reference does not know is reported
    too, and so is any cell that evaluates to an error. ``values`` are the recalculated cells
    when the caller already has them; otherwise the workbook is recalculated here.
    """
    expected = build_workbook(project).expected
    actual = recalculate(path) if values is None else values
    present = formula_cells(path)
    report = VerifyReport()

    for sheet in VERIFIED_SHEETS:
        for coord in sorted(present.get(sheet, set())):
            if (sheet, coord) not in expected:
                report.mismatches.append(Mismatch(sheet, coord, None, "no reference value"))

    for (sheet, coord), want in sorted(expected.items()):
        if coord not in present.get(sheet, set()):
            report.mismatches.append(Mismatch(sheet, coord, want, "not a formula in the file"))
            continue
        got = actual.get((sheet.upper(), coord))
        report.compared += 1
        if not isinstance(got, float) or abs(got - want) > TOLERANCE:
            report.mismatches.append(Mismatch(sheet, coord, want, got))
    return report
