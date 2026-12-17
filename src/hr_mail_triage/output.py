"""Writers and renderers for tickets: CSV, JSONL, console table, markdown summary."""

from __future__ import annotations

import csv
from collections import Counter
from collections.abc import Iterable, Sequence
from datetime import date
from pathlib import Path

from .models import CATEGORIES, PRIORITIES, TICKET_FIELDS, Ticket

CSV_COLUMNS: tuple[str, ...] = TICKET_FIELDS

ENGINE_LABELS: dict[str, str] = {
    "rules": "rules (offline)",
    "llm": "llm with rule fallback",
}

_TABLE_HEADERS: tuple[str, ...] = (
    "id",
    "employee",
    "category",
    "priority",
    "start",
    "end",
    "review",
    "engine",
    "conf",
)
_TABLE_CAPS: tuple[int, ...] = (30, 20, 9, 8, 10, 10, 6, 6, 5)


def engine_label(engine: str) -> str:
    return ENGINE_LABELS.get(engine, engine)


def _csv_row(ticket: Ticket) -> list[str]:
    data = ticket.to_dict()
    row: list[str] = []
    for column in CSV_COLUMNS:
        value = data[column]
        if value is None:
            row.append("")
        elif isinstance(value, bool):
            row.append("true" if value else "false")
        elif column == "confidence":
            row.append(f"{float(value):.2f}")
        else:
            row.append(str(value))
    return row


def write_csv(tickets: Iterable[Ticket], path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(CSV_COLUMNS)
        for ticket in tickets:
            writer.writerow(_csv_row(ticket))
    return target


def write_jsonl(tickets: Iterable[Ticket], path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8", newline="\n") as handle:
        for ticket in tickets:
            handle.write(ticket.to_json() + "\n")
    return target


def _table_row(ticket: Ticket) -> list[str]:
    return [
        ticket.id,
        ticket.employee_name or "-",
        ticket.category,
        ticket.priority,
        ticket.start_date or "-",
        ticket.end_date or "-",
        "yes" if ticket.needs_human_review else "no",
        ticket.engine,
        f"{ticket.confidence:.2f}",
    ]


def _fit(value: str, width: int) -> str:
    if len(value) <= width:
        return value
    if width <= 2:
        return value[:width]
    return value[: width - 2] + ".."


def render_table(tickets: Sequence[Ticket]) -> str:
    """Render the tickets as a fixed-width ASCII table."""
    rows = [_table_row(ticket) for ticket in tickets]
    widths: list[int] = []
    for index, (header, cap) in enumerate(zip(_TABLE_HEADERS, _TABLE_CAPS, strict=True)):
        longest = max((len(row[index]) for row in rows), default=0)
        widths.append(min(cap, max(len(header), longest)))

    def render_row(cells: Sequence[str]) -> str:
        return "  ".join(
            _fit(cell, width).ljust(width)
            for cell, width in zip(cells, widths, strict=True)
        ).rstrip()

    lines = [
        render_row(list(_TABLE_HEADERS)),
        "  ".join("-" * width for width in widths),
    ]
    lines.extend(render_row(row) for row in rows)
    return "\n".join(lines)


def render_summary(tickets: Sequence[Ticket], *, today: date, engine: str) -> str:
    """Table plus footer counts; this is what the CLI prints."""
    if not tickets:
        return f"no tickets | engine: {engine_label(engine)} | today: {today.isoformat()}"
    review = sum(1 for ticket in tickets if ticket.needs_human_review)
    fallbacks = sum(1 for ticket in tickets if ticket.fallback_reason)
    categories = Counter(ticket.category for ticket in tickets)
    priorities = Counter(ticket.priority for ticket in tickets)
    lines = [
        render_table(tickets),
        (
            f"{len(tickets)} emails | {review} need review | "
            f"engine: {engine_label(engine)} | today: {today.isoformat()}"
        ),
        "by category: "
        + ", ".join(
            f"{category}={categories[category]}" for category in CATEGORIES if categories[category]
        ),
        "by priority: "
        + ", ".join(
            f"{priority}={priorities[priority]}" for priority in PRIORITIES if priorities[priority]
        ),
    ]
    if fallbacks:
        lines.append(f"llm fallbacks: {fallbacks} -> rule engine")
    return "\n".join(lines)


def _md(value: str) -> str:
    return " ".join(value.split()).replace("|", "\\|")


def render_summary_markdown(
    tickets: Sequence[Ticket], *, today: date, engine: str, input_label: str = ""
) -> str:
    """Committed run summary written to <output>/summary.md."""
    categories = Counter(ticket.category for ticket in tickets)
    priorities = Counter(ticket.priority for ticket in tickets)
    review = sum(1 for ticket in tickets if ticket.needs_human_review)
    fallbacks = sum(1 for ticket in tickets if ticket.fallback_reason)

    lines = ["# Triage summary", ""]
    if input_label:
        lines.append(f"- Input: `{input_label}`")
    lines.append(f"- Emails processed: {len(tickets)}")
    lines.append(f"- Reference date (`--today`): {today.isoformat()}")
    lines.append(f"- Engine: {engine_label(engine)}")
    lines.append(f"- Tickets needing human review: {review}")
    if fallbacks:
        lines.append(f"- LLM fallbacks to the rule engine: {fallbacks}")

    lines.extend(["", "## Counts", "", "| Category | Tickets |", "| --- | ---: |"])
    for category in CATEGORIES:
        lines.append(f"| {category} | {categories[category]} |")
    lines.extend(["", "| Priority | Tickets |", "| --- | ---: |"])
    for priority in PRIORITIES:
        lines.append(f"| {priority} | {priorities[priority]} |")

    lines.extend(
        [
            "",
            "## Tickets",
            "",
            "| ID | Employee | Category | Priority | Start | End | Review | Engine | Confidence "
            "| Summary |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | ---: | --- |",
        ]
    )
    for ticket in tickets:
        cells = [
            _md(ticket.id),
            _md(ticket.employee_name or "-"),
            ticket.category,
            ticket.priority,
            ticket.start_date or "-",
            ticket.end_date or "-",
            "yes" if ticket.needs_human_review else "no",
            ticket.engine,
            f"{ticket.confidence:.2f}",
            _md(ticket.summary),
        ]
        lines.append("| " + " | ".join(cells) + " |")
    lines.append("")
    return "\n".join(lines)


def write_outputs(
    tickets: Iterable[Ticket],
    output_dir: str | Path,
    *,
    today: date,
    engine: str,
    input_label: str = "",
) -> list[Path]:
    """Write tickets.csv, tickets.jsonl and summary.md into output_dir."""
    items = list(tickets)
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    csv_path = write_csv(items, out / "tickets.csv")
    jsonl_path = write_jsonl(items, out / "tickets.jsonl")
    summary_path = out / "summary.md"
    summary_path.write_text(
        render_summary_markdown(items, today=today, engine=engine, input_label=input_label),
        encoding="utf-8",
    )
    return [csv_path, jsonl_path, summary_path]
