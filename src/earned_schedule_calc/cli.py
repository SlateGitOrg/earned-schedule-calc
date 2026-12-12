"""Command line interface: generate, build, verify, status, backtest."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from earned_schedule_calc import backtest as bt
from earned_schedule_calc.dataset import load_dataset, write_dataset
from earned_schedule_calc.generator import generate as generate_dataset
from earned_schedule_calc.report import format_status
from earned_schedule_calc.verify import verify_workbook
from earned_schedule_calc.workbook import build_workbook

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    rich_markup_mode=None,
    help="Earned Schedule status workbook and forecasting backtest for EPC projects.",
)

DataOption = Annotated[Path, typer.Option("--data", help="Dataset directory.")]


@app.command()
def generate(
    seed: Annotated[int, typer.Option(help="Random seed.")] = 9,
    out: Annotated[Path, typer.Option(help="Directory to write the dataset to.")] = Path("data"),
) -> None:
    """Generate 36 completed projects and one live project with a hidden outcome."""
    dataset = generate_dataset(seed)
    write_dataset(dataset, out)
    late = sum(p.actual_duration > p.planned_duration for p in dataset.completed)  # type: ignore[operator]
    typer.echo(
        f"Wrote {len(dataset.completed)} completed projects ({late} finished late) and "
        f"live project {dataset.in_flight.project_id} to {out}"
    )


@app.command()
def build(
    out: Annotated[Path, typer.Option(help="Workbook to write.")] = Path("out/status.xlsx"),
    data: DataOption = Path("data"),
) -> None:
    """Write the live-formula status workbook for the live project."""
    project = load_dataset(data, with_truth=False).in_flight
    try:
        built = build_workbook(project)
    except ValueError as error:
        typer.echo(f"cannot build the workbook: {error}", err=True)
        raise typer.Exit(1) from error
    out.parent.mkdir(parents=True, exist_ok=True)
    built.workbook.save(out)
    typer.echo(f"Wrote {out} with {len(built.expected)} formula cells")


@app.command()
def verify(
    workbook: Annotated[Path, typer.Argument(help="Workbook written by build.")] = Path(
        "out/status.xlsx"
    ),
    data: DataOption = Path("data"),
) -> None:
    """Recalculate the workbook and compare every formula cell with the reference."""
    if not workbook.exists():
        typer.echo(f"{workbook} does not exist; run build first", err=True)
        raise typer.Exit(2)
    project = load_dataset(data, with_truth=False).in_flight
    report = verify_workbook(workbook, project)
    if report.ok:
        typer.echo(f"OK: {report.compared} formula cells match the reference within 1e-6")
        return
    typer.echo(f"FAIL: {len(report.mismatches)} of {report.compared} cells differ", err=True)
    for mismatch in report.mismatches[:20]:
        typer.echo(f"  {mismatch}", err=True)
    raise typer.Exit(1)


@app.command()
def status(data: DataOption = Path("data")) -> None:
    """Print the live project's summary and its flagged accounts."""
    typer.echo(format_status(load_dataset(data, with_truth=False).in_flight))


@app.command()
def backtest(
    out: Annotated[Path, typer.Option(help="Summary CSV to write.")] = Path("out/backtest.csv"),
    data: DataOption = Path("data"),
) -> None:
    """Backtest the forecasts on completed projects at 25, 50, 75 and 90 percent earned."""
    dataset = load_dataset(data)
    rows, summary = bt.run_backtest(dataset)
    out.parent.mkdir(parents=True, exist_ok=True)
    summary.to_csv(out, index=False, float_format="%.4f")
    detail_path = out.with_name(out.stem + "_detail" + out.suffix)
    rows.to_csv(detail_path, index=False, float_format="%.4f")
    typer.echo(bt.format_summary(summary))
    typer.echo(f"\nWrote {out} and {detail_path.name}")
    if dataset.truth is not None:
        score = bt.score_live(dataset.in_flight, dataset.truth)
        typer.echo(
            f"\nLive project {dataset.in_flight.project_id}, scored against its hidden outcome "
            f"(finish month {score.actual_duration}):\n"
            f"  PD / SPI($)  {score.finish_by_spi_cost:5.1f}  error {score.error_spi_cost:+5.1f}\n"
            f"  PD / SPI(t)  {score.finish_by_spi_t:5.1f}  error {score.error_spi_t:+5.1f}"
        )
