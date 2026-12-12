"""Recalculate a workbook with the ``formulas`` engine and return the computed cell values."""

from __future__ import annotations

import contextlib
import io
import re
import warnings
from pathlib import Path

import numpy as np

CellValue = float | str
Values = dict[tuple[str, str], CellValue]

_KEY = re.compile(r"^'\[[^\]]*\](?P<sheet>[^']+)'!(?P<cell>[A-Z]+[0-9]+)$")


def _scalar(value: object) -> CellValue:
    """First element of the engine's 1x1 array, as a float or an error string."""
    item = np.asarray(value, dtype=object).ravel()[0]
    if isinstance(item, bool | int | float | np.number):
        return float(item)
    return str(item)


def recalculate(path: str | Path) -> Values:
    """Load ``path``, compute every formula, and map (sheet, cell) to its value.

    Two kinds of engine noise are suppressed here and nowhere else: the ``SyntaxWarning`` that
    Python prints while compiling the engine's own modules on first import, and the progress
    bar the engine writes to stderr while it compiles and solves the cell graph.
    """
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        import formulas

    with contextlib.redirect_stderr(io.StringIO()), warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = formulas.ExcelModel().loads(str(path)).finish()
        solution = model.calculate()

    values: Values = {}
    for key, cell in solution.items():
        match = _KEY.match(str(key))
        if match is None:  # ranges and defined names
            continue
        values[(match["sheet"].upper(), match["cell"])] = _scalar(cell.value)
    return values
