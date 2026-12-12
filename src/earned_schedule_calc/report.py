"""Plain-text status summary for the live project."""

from __future__ import annotations

from earned_schedule_calc.model import Project
from earned_schedule_calc.reference import Metrics, cost_flag, schedule_flag


def flagged_accounts(project: Project, month: int) -> list[tuple[str, Metrics]]:
    """Accounts with TCPI - CPI above 0.10 or SPI(t) below 0.90, in account order."""
    out = []
    for i, name in enumerate(project.accounts):
        m = project.account_status(i, month)
        if cost_flag(m) or schedule_flag(m):
            out.append((name, m))
    return out


def format_status(project: Project) -> str:
    at = project.status_month
    if at is None:
        raise ValueError("status needs a project with a status month")
    m = project.status(at)
    pd_ = project.planned_duration
    lines = [
        f"Project {project.project_id}: planned {pd_} months, status month {at}, "
        f"{len(project.accounts)} control accounts",
        "",
        f"BAC                    ${m.bac:>13,.0f}",
        f"PV                     ${m.pv:>13,.0f}",
        f"EV                     ${m.ev:>13,.0f}",
        f"AC                     ${m.ac:>13,.0f}",
        f"CPI                     {m.cpi:>13.3f}",
        f"SPI($)                  {m.spi_cost:>13.3f}",
        f"ES (months)             {m.es:>13.2f}",
        f"SV(t) (months)          {m.sv_t:>13.2f}",
        f"SPI(t)                  {m.spi_t:>13.3f}",
        "",
        f"Finish by PD / SPI($)   {m.finish_by_spi_cost:>13.1f} months",
        f"Finish by PD / SPI(t)   {m.finish_by_spi_t:>13.1f} months",
        f"EAC_CPI                ${m.eac_cpi:>13,.0f}",
        f"EAC_composite          ${m.eac_composite:>13,.0f}",
        f"TCPI                    {m.tcpi:>13.3f}",
        "",
        "Flagged accounts (TCPI - CPI > 0.10, SPI(t) < 0.90):",
        f"  {'Account':<36}{'CPI':>7}{'TCPI':>7}{'SPI(t)':>8}  Flags",
    ]
    for name, a in flagged_accounts(project, at):
        flags = ", ".join(
            label for label, hit in (("cost", cost_flag(a)), ("schedule", schedule_flag(a))) if hit
        )
        lines.append(f"  {name:<36}{a.cpi:>7.3f}{a.tcpi:>7.2f}{a.spi_t:>8.3f}  {flags}")
    return "\n".join(lines)
