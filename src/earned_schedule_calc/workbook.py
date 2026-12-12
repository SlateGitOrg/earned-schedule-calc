"""Build the live-formula status workbook for one project.

Sheets
------
Baseline  PV by account x month, plus a project total row (values)
Actuals   EV and AC by account x month to date, each with a project total row (values)
Status    cumulative PV, EV, AC per month; ES by MATCH + INDEX; all project indices
Accounts  the same indices per account, EAC variants, TCPI and the two flags
Forecast  project status at the status month, finish month and EAC variants
Checks    account sums against project totals

Every formula cell is written together with the value the Python reference expects for
it, so ``verify`` can compare a recalculated workbook with the reference cell by cell.

Match keys. Excel's approximate MATCH returns the last of several equal values, while other
engines return the first. The cumulative PV of an account is flat before it starts and after
it finishes, so ES would depend on the engine. Each cumulative curve therefore has a key
column ``cum + month x 0.0001`` that is strictly increasing, and the lookup value is
``EV + PD x 0.0001``. Both pick the last month with cum <= EV whenever amounts are whole
cents and PD x 0.0001 < 0.01.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from openpyxl import Workbook
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter as L  # noqa: N817
from openpyxl.worksheet.worksheet import Worksheet

from earned_schedule_calc.model import Project
from earned_schedule_calc.reference import (
    CPI_FLAG_GAP,
    SPI_T_FLAG,
    TCPI_CAP,
    cost_flag,
    excel_round,
    schedule_flag,
)

KEY_STEP = 0.0001
SHEETS = ("Baseline", "Actuals", "Status", "Accounts", "Forecast", "Checks")
VERIFIED_SHEETS = ("Status", "Accounts", "Forecast", "Checks")
STATUS_FIRST_ROW = 7  # month 0 sits on this row of the Status sheet
ACCOUNT_FIRST_ROW = 3

HEADER_FILL = PatternFill("solid", fgColor="1F3A5F")
HEADER_FONT = Font(bold=True, color="FFFFFF")
FLAG_FILL = PatternFill("solid", fgColor="F4B6B6")
MONEY = "#,##0"
INDEX_FMT = "0.0000"
MONTH_FMT = "0.00"

Expected = dict[tuple[str, str], float]


@dataclass
class BuiltWorkbook:
    workbook: Workbook
    expected: Expected = field(default_factory=dict)


def es_formula(
    ev: str, c: str, cum: str, key: str, pd_ref: str, at_ref: str, *, row_wise: bool = False
) -> str:
    """Excel text for ES. ``cum`` is a one-column (or, with ``row_wise``, one-row) range and
    ``key`` the matching strictly increasing match-key range.

    Once EV reaches the BAC, ES is the baseline completion month: the number of months
    whose cumulative PV is below the BAC (whole dollars), found as
    ``MATCH(BAC - 0.5 + PD x step, key)``.
    """

    def at(n: str) -> str:
        return f"INDEX({cum},1,{n})" if row_wise else f"INDEX({cum},{n})"

    return (
        f"=IF({ev}>={at(pd_ref + '+1')},"
        f"MATCH({at(pd_ref + '+1')}-0.5+{pd_ref}*{KEY_STEP},{key},1),"
        f"IF({ev}<=0,MIN({at_ref},{c}),"
        f"{c}+({ev}-{at(c + '+1')})/({at('MIN(' + c + '+2,' + pd_ref + '+1)')}-{at(c + '+1')})))"
    )


class _Sheet:
    """A worksheet that records the expected value of every formula written to it."""

    def __init__(self, ws: Worksheet, expected: Expected) -> None:
        self.ws, self.expected = ws, expected

    def value(self, coord: str, v: object, fmt: str | None = None) -> None:
        self.ws[coord] = v
        if fmt:
            self.ws[coord].number_format = fmt

    def formula(self, coord: str, text: str, expected: float, fmt: str | None = None) -> None:
        assert text.startswith("=")
        self.ws[coord] = text
        self.expected[(self.ws.title, coord)] = float(expected)
        if fmt:
            self.ws[coord].number_format = fmt

    def header(self, row: int, labels: list[object], first_col: int = 1) -> None:
        for k, label in enumerate(labels):
            cell = self.ws.cell(row=row, column=first_col + k, value=label)
            cell.fill, cell.font = HEADER_FILL, HEADER_FONT
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)


def build_workbook(project: Project) -> BuiltWorkbook:
    if project.status_month is None:
        raise ValueError("the status workbook needs a project with a status month")
    pd_, at = project.planned_duration, project.status_month
    if not 1 <= at <= pd_:
        raise ValueError("status month must be within the planned duration")
    now = project.status(at)
    if now.spi_cost <= 0 or now.spi_t <= 0:
        # PD / index is undefined; the Forecast formulas would show #DIV/0! where the
        # reference has NaN, so refuse to write a workbook that verify cannot judge.
        raise ValueError("the forecast needs SPI($) and SPI(t) above zero at the status month")

    wb = Workbook()
    wb.remove(wb.active)
    expected: Expected = {}
    sheets = {name: _Sheet(wb.create_sheet(name), expected) for name in SHEETS}
    _baseline(sheets["Baseline"], project)
    _actuals(sheets["Actuals"], project)
    _status(sheets["Status"], project)
    _accounts(sheets["Accounts"], project)
    _forecast(sheets["Forecast"], project)
    _checks(sheets["Checks"], project)
    for name, sheet in sheets.items():
        sheet.ws.sheet_properties.tabColor = "1F3A5F" if name in VERIFIED_SHEETS else "8896A6"
    return BuiltWorkbook(wb, expected)


# ---------------------------------------------------------------- input sheets


def _baseline(s: _Sheet, p: Project) -> None:
    pd_, n = p.planned_duration, len(p.accounts)
    s.header(1, ["Account", *range(1, pd_ + 1)])
    for i, name in enumerate(p.accounts):
        s.value(f"A{i + 2}", name)
        for m in range(pd_):
            s.value(f"{L(m + 2)}{i + 2}", int(p.pv[i, m]), MONEY)
    s.value(f"A{n + 2}", "Project total")
    s.ws[f"A{n + 2}"].font = Font(bold=True)
    for m in range(pd_):
        s.value(f"{L(m + 2)}{n + 2}", int(p.pv[:, m].sum()), MONEY)
    s.ws.column_dimensions["A"].width = 36
    s.ws.freeze_panes = "B2"


def actuals_rows(n: int) -> dict[str, int]:
    """Row numbers of the two blocks on the Actuals sheet."""
    return {
        "ev_head": 1,
        "ev_first": 2,
        "ev_total": n + 2,
        "ac_head": n + 4,
        "ac_first": n + 5,
        "ac_total": 2 * n + 5,
    }


def _actuals(s: _Sheet, p: Project) -> None:
    n, at = len(p.accounts), p.months_reported
    rows = actuals_rows(n)
    for label, key, data in (("EV by month ($)", "ev", p.ev), ("AC by month ($)", "ac", p.ac)):
        head, first, total = rows[f"{key}_head"], rows[f"{key}_first"], rows[f"{key}_total"]
        s.header(head, [label, *range(1, at + 1)])
        for i, name in enumerate(p.accounts):
            s.value(f"A{first + i}", name)
            for m in range(at):
                s.value(f"{L(m + 2)}{first + i}", int(data[i, m]), MONEY)
        s.value(f"A{total}", "Project total")
        s.ws[f"A{total}"].font = Font(bold=True)
        for m in range(at):
            s.value(f"{L(m + 2)}{total}", int(data[:, m].sum()), MONEY)
    s.ws.column_dimensions["A"].width = 36
    s.ws.freeze_panes = "B2"


# ---------------------------------------------------------------- status sheet


def _status(s: _Sheet, p: Project) -> None:
    pd_, at, n = p.planned_duration, p.status_month, len(p.accounts)
    assert at is not None
    first, last = STATUS_FIRST_ROW, STATUS_FIRST_ROW + pd_
    cum_rng, key_rng = f"$B${first}:$B${last}", f"$C${first}:$C${last}"
    base_total = n + 2
    rows = actuals_rows(n)

    s.value("A1", "Project")
    s.value("B1", p.project_id)
    s.value("A2", "Planned duration PD (months)")
    s.value("B2", pd_)
    s.value("A3", "Status month AT")
    s.value("B3", at)
    s.value("A4", "Budget at completion BAC ($)")
    s.formula("B4", f"=SUM(Baseline!B{base_total}:{L(pd_ + 1)}{base_total})", p.bac, MONEY)
    for r in range(1, 5):
        s.ws[f"A{r}"].font = Font(bold=True)

    s.header(
        first - 1,
        [
            "Month",
            "Cum PV",
            "Match key",
            "Cum EV",
            "Cum AC",
            "C (whole months)",
            "ES",
            "SV ($)",
            "SPI($)",
            "CV ($)",
            "CPI",
            "SV(t)",
            "SPI(t)",
        ],
    )
    s.ws.row_dimensions[first - 1].height = 32
    cum_pv = p.cum_pv
    for m in range(pd_ + 1):
        r = first + m
        s.value(f"A{r}", m)
        if m == 0:
            s.value(f"B{r}", 0, MONEY)
        else:
            s.formula(
                f"B{r}", f"=SUM(Baseline!$B${base_total}:{L(m + 1)}${base_total})", cum_pv[m], MONEY
            )
        s.formula(f"C{r}", f"=B{r}+A{r}*{KEY_STEP}", cum_pv[m] + m * KEY_STEP, "#,##0.0000")
        if m == 0 or m > at:
            continue
        st = p.status(m)
        ev_tot, ac_tot = rows["ev_total"], rows["ac_total"]
        s.formula(f"D{r}", f"=SUM(Actuals!$B${ev_tot}:{L(m + 1)}${ev_tot})", st.ev, MONEY)
        s.formula(f"E{r}", f"=SUM(Actuals!$B${ac_tot}:{L(m + 1)}${ac_tot})", st.ac, MONEY)
        s.formula(f"F{r}", f"=MATCH(D{r}+$B$2*{KEY_STEP},{key_rng},1)-1", st.whole_months)
        s.formula(
            f"G{r}",
            es_formula(f"D{r}", f"F{r}", cum_rng, key_rng, "$B$2", f"A{r}"),
            st.es,
            MONTH_FMT,
        )
        s.formula(f"H{r}", f"=D{r}-B{r}", st.sv, MONEY)
        s.formula(f"I{r}", f"=IF(B{r}>0,D{r}/B{r},1)", st.spi_cost, INDEX_FMT)
        s.formula(f"J{r}", f"=D{r}-E{r}", st.cv, MONEY)
        s.formula(f"K{r}", f"=IF(E{r}>0,D{r}/E{r},1)", st.cpi, INDEX_FMT)
        s.formula(f"L{r}", f"=G{r}-A{r}", st.sv_t, MONTH_FMT)
        s.formula(f"M{r}", f"=G{r}/A{r}", st.spi_t, INDEX_FMT)
    s.ws.column_dimensions["A"].width = 30
    for col in "BCDEFGHIJKLM":
        s.ws.column_dimensions[col].width = 14
    s.ws.freeze_panes = f"B{first}"


# -------------------------------------------------------------- accounts sheet


def _accounts(s: _Sheet, p: Project) -> None:
    pd_, at, n = p.planned_duration, p.status_month, len(p.accounts)
    assert at is not None
    cum_col, key_col = 17, 17 + pd_ + 2  # Q, then a blank column, then the key block
    s.value("A1", "Control accounts at the status month")
    s.value(f"{L(cum_col)}1", "Cumulative PV by month ($)")
    s.value(f"{L(key_col)}1", "Match key by month")
    s.header(
        2,
        [
            "Account", "BAC", "PV", "EV", "AC", "CPI", "SPI($)", "C (whole months)", "ES",
            "SPI(t)", "EAC_CPI", "EAC_composite", "TCPI", "TCPI - CPI > 0.10", "SPI(t) < 0.90",
        ],
    )  # fmt: skip
    s.header(2, list(range(pd_ + 1)), cum_col)
    s.header(2, list(range(pd_ + 1)), key_col)
    s.ws.row_dimensions[2].height = 32

    rows = actuals_rows(n)
    base_last, at_col = L(pd_ + 1), L(at + 1)
    acc_cum = p.account_cum_pv
    for i, name in enumerate(p.accounts):
        r, br = ACCOUNT_FIRST_ROW + i, i + 2
        er, ar = rows["ev_first"] + i, rows["ac_first"] + i
        cum_row = f"${L(cum_col)}{r}:${L(cum_col + pd_)}{r}"
        key_row = f"${L(key_col)}{r}:${L(key_col + pd_)}{r}"
        st = p.account_status(i, at)

        s.value(f"A{r}", name)
        for m in range(pd_ + 1):
            cc = f"{L(cum_col + m)}{r}"
            if m == 0:
                s.value(cc, 0, MONEY)
            else:
                s.formula(cc, f"=SUM(Baseline!$B{br}:{L(m + 1)}{br})", acc_cum[i, m], MONEY)
            s.formula(
                f"{L(key_col + m)}{r}",
                f"={cc}+{L(key_col + m)}$2*{KEY_STEP}",
                acc_cum[i, m] + m * KEY_STEP,
                "#,##0.0000",
            )
        s.formula(f"B{r}", f"=SUM(Baseline!B{br}:{base_last}{br})", st.bac, MONEY)
        s.formula(f"C{r}", f"=SUM(Baseline!B{br}:{at_col}{br})", st.pv, MONEY)
        s.formula(f"D{r}", f"=SUM(Actuals!B{er}:{at_col}{er})", st.ev, MONEY)
        s.formula(f"E{r}", f"=SUM(Actuals!B{ar}:{at_col}{ar})", st.ac, MONEY)
        s.formula(f"F{r}", f"=IF(E{r}>0,D{r}/E{r},1)", st.cpi, INDEX_FMT)
        s.formula(f"G{r}", f"=IF(C{r}>0,D{r}/C{r},1)", st.spi_cost, INDEX_FMT)
        s.formula(f"H{r}", f"=MATCH(D{r}+Status!$B$2*{KEY_STEP},{key_row},1)-1", st.whole_months)
        s.formula(
            f"I{r}",
            es_formula(
                f"D{r}", f"H{r}", cum_row, key_row, "Status!$B$2", "Status!$B$3", row_wise=True
            ),
            st.es,
            MONTH_FMT,
        )
        s.formula(f"J{r}", f"=I{r}/Status!$B$3", st.spi_t, INDEX_FMT)
        s.formula(f"K{r}", f"=IF(F{r}>0,B{r}/F{r},B{r})", st.eac_cpi, MONEY)
        s.formula(
            f"L{r}", f"=E{r}+(B{r}-D{r})/IF(F{r}*J{r}>0,F{r}*J{r},1)", st.eac_composite, MONEY
        )
        s.formula(
            f"M{r}",
            f"=IF(B{r}-D{r}<=0,0,IF(B{r}-E{r}>0,MIN({TCPI_CAP},(B{r}-D{r})/(B{r}-E{r})),{TCPI_CAP}))",
            st.tcpi,
            INDEX_FMT,
        )
        s.formula(f"N{r}", f"=IF(M{r}-F{r}>{CPI_FLAG_GAP},1,0)", int(cost_flag(st)))
        s.formula(f"O{r}", f"=IF(AND(D{r}<B{r},J{r}<{SPI_T_FLAG}),1,0)", int(schedule_flag(st)))
    last = ACCOUNT_FIRST_ROW + n - 1
    s.ws.conditional_formatting.add(
        f"N{ACCOUNT_FIRST_ROW}:O{last}", CellIsRule(operator="equal", formula=["1"], fill=FLAG_FILL)
    )
    s.ws.column_dimensions["A"].width = 36
    for col in range(2, 16):
        s.ws.column_dimensions[L(col)].width = 13
    s.ws.freeze_panes = f"B{ACCOUNT_FIRST_ROW}"


# -------------------------------------------------------------- forecast sheet


def _forecast(s: _Sheet, p: Project) -> None:
    pd_, at = p.planned_duration, p.status_month
    assert at is not None
    st = p.status(at)
    first, last = STATUS_FIRST_ROW, STATUS_FIRST_ROW + pd_

    def pick(col: str) -> str:
        return f"=INDEX(Status!${col}${first}:${col}${last},$B$3+1)"

    s.header(1, ["Metric", "Value", "Basis"])
    rows: list[tuple[str, str, float, str, str]] = [
        ("Planned duration PD (months)", "=Status!B2", pd_, "0", "Baseline"),
        ("Status month AT", "=Status!B3", at, "0", "Reporting date"),
        ("BAC ($)", "=Status!B4", st.bac, MONEY, "Sum of the baseline"),
        ("PV ($)", pick("B"), st.pv, MONEY, "Cumulative planned value at AT"),
        ("EV ($)", pick("D"), st.ev, MONEY, "Cumulative earned value at AT"),
        ("AC ($)", pick("E"), st.ac, MONEY, "Cumulative actual cost at AT"),
        ("ES (months)", pick("G"), st.es, MONTH_FMT, "Month when PV equalled EV"),
        ("CPI", pick("K"), st.cpi, INDEX_FMT, "EV / AC"),
        ("SPI($)", pick("I"), st.spi_cost, INDEX_FMT, "EV / PV"),
        ("SPI(t)", pick("M"), st.spi_t, INDEX_FMT, "ES / AT"),
        ("SV(t) (months)", pick("L"), st.sv_t, MONTH_FMT, "ES - AT"),
        (
            "TCPI",
            f"=IF(B4-B6<=0,0,IF(B4-B7>0,MIN({TCPI_CAP},(B4-B6)/(B4-B7)),{TCPI_CAP}))",
            st.tcpi,
            INDEX_FMT,
            "(BAC - EV) / (BAC - AC)",
        ),
        ("Finish month by SPI($)", "=B2/B10", st.finish_by_spi_cost, MONTH_FMT, "PD / SPI($)"),
        (
            "Finish month by SPI(t)",
            "=B2/B11",
            st.finish_by_spi_t,
            MONTH_FMT,
            "IEAC(t) = PD / SPI(t)",
        ),
        (
            "Finish by SPI($), rounded",
            "=ROUND(B14,1)",
            excel_round(st.finish_by_spi_cost, 1),
            MONTH_FMT,
            "",
        ),
        (
            "Finish by SPI(t), rounded",
            "=ROUND(B15,1)",
            excel_round(st.finish_by_spi_t, 1),
            MONTH_FMT,
            "",
        ),
        ("Slip vs plan by SPI($)", "=B14-B2", st.finish_by_spi_cost - pd_, MONTH_FMT, "Months"),
        ("Slip vs plan by SPI(t)", "=B15-B2", st.finish_by_spi_t - pd_, MONTH_FMT, "Months"),
        ("EAC_CPI ($)", "=IF(B9>0,B4/B9,B4)", st.eac_cpi, MONEY, "BAC / CPI"),
        (
            "EAC_composite ($)",
            "=B7+(B4-B6)/IF(B9*B11>0,B9*B11,1)",
            st.eac_composite,
            MONEY,
            "AC + (BAC - EV) / (CPI x SPI(t))",
        ),
    ]
    for k, (label, text, value, fmt, note) in enumerate(rows):
        r = k + 2
        s.value(f"A{r}", label)
        s.formula(f"B{r}", text, value, fmt)
        s.value(f"C{r}", note)
    s.ws.column_dimensions["A"].width = 32
    s.ws.column_dimensions["B"].width = 16
    s.ws.column_dimensions["C"].width = 38


# ---------------------------------------------------------------- checks sheet


def _checks(s: _Sheet, p: Project) -> None:
    pd_, at, n = p.planned_duration, p.status_month, len(p.accounts)
    assert at is not None
    rows = actuals_rows(n)
    s.header(1, ["Month", "PV: accounts - total", "EV: accounts - total", "AC: accounts - total"])
    s.header(1, ["Check", "Pass (1 = yes)"], 6)
    for m in range(1, pd_ + 1):
        r, c = m + 1, L(m + 1)
        s.value(f"A{r}", m)
        s.formula(f"B{r}", f"=ROUND(SUM(Baseline!{c}2:{c}{n + 1})-Baseline!{c}{n + 2},6)", 0.0)
        if m <= at:
            for col, key in (("C", "ev"), ("D", "ac")):
                first, total = rows[f"{key}_first"], rows[f"{key}_total"]
                text = f"=ROUND(SUM(Actuals!{c}{first}:{c}{first + n - 1})-Actuals!{c}{total},6)"
                s.formula(f"{col}{r}", text, 0.0)
    end = pd_ + 1
    acc_last = ACCOUNT_FIRST_ROW + n - 1
    checks = [
        ("PV: accounts sum to project, every month", f"B2:B{end}"),
        ("EV: accounts sum to project, every month", f"C2:C{at + 1}"),
        ("AC: accounts sum to project, every month", f"D2:D{at + 1}"),
    ]
    for k, (label, rng) in enumerate(checks):
        r = k + 2
        s.value(f"F{r}", label)
        s.formula(f"G{r}", f"=IF(AND(MAX({rng})=0,MIN({rng})=0),1,0)", 1)
    for k, (label, acc_col, fc_row) in enumerate(
        [("PV to date: accounts = Forecast", "C", 5), ("EV to date: accounts = Forecast", "D", 6),
         ("AC to date: accounts = Forecast", "E", 7)]
    ):  # fmt: skip
        r = k + 5
        s.value(f"F{r}", label)
        accounts_sum = f"SUM(Accounts!{acc_col}{ACCOUNT_FIRST_ROW}:{acc_col}{acc_last})"
        text = f"=IF(ROUND({accounts_sum}-Forecast!B{fc_row},6)=0,1,0)"
        s.formula(f"G{r}", text, 1)
    s.value("F8", "All checks pass")
    s.ws["F8"].font = Font(bold=True)
    s.formula("G8", "=IF(AND(G2=1,G3=1,G4=1,G5=1,G6=1,G7=1),1,0)", 1)
    s.ws.column_dimensions["F"].width = 44
    for col in "ABCD":
        s.ws.column_dimensions[col].width = 20
