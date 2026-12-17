"""CSV/JSONL writers, console table and markdown summary."""

from __future__ import annotations

import csv
import json
from datetime import date

from hr_mail_triage.models import TICKET_FIELDS, Ticket
from hr_mail_triage.output import (
    CSV_COLUMNS,
    render_summary,
    render_summary_markdown,
    render_table,
    write_csv,
    write_jsonl,
    write_outputs,
)

TODAY = date(2026, 2, 16)


def ticket(
    ticket_id: str = "0001",
    *,
    employee: str | None = "Giulia Bianchi",
    category: str = "ferie",
    priority: str = "normal",
    start: str | None = "2026-03-03",
    end: str | None = "2026-03-07",
    summary: str = "Richiesta ferie dal 3 marzo 2026 al 7 marzo 2026.",
    review: bool = False,
    rationale: str = "Nessuna revisione necessaria.",
    engine: str = "rules",
    confidence: float = 0.85,
    fallback_reason: str | None = None,
) -> Ticket:
    return Ticket(
        id=ticket_id,
        received_at="2026-02-16T09:12:00+01:00",
        employee_name=employee,
        category=category,
        priority=priority,
        start_date=start,
        end_date=end,
        summary=summary,
        needs_human_review=review,
        review_rationale=rationale,
        engine=engine,
        confidence=confidence,
        fallback_reason=fallback_reason,
    )


def test_csv_header_matches_ticket_fields():
    assert CSV_COLUMNS == TICKET_FIELDS


def test_write_csv_rows_and_formatting(tmp_path):
    tickets = [
        ticket(),
        ticket(
            "0002",
            employee=None,
            category="altro",
            priority="low",
            start=None,
            end=None,
            summary='Messaggio da classificare: «richiesta con "virgolette", virgola».',
            review=True,
            rationale="Revisione umana consigliata: categoria non riconosciuta.",
            confidence=0.25,
        ),
    ]
    path = write_csv(tickets, tmp_path / "out" / "tickets.csv")
    assert path.is_file()
    raw = path.read_text(encoding="utf-8")
    assert "\r" not in raw
    rows = list(csv.DictReader(raw.splitlines()))
    assert len(rows) == 2
    assert rows[0]["id"] == "0001"
    assert rows[0]["employee_name"] == "Giulia Bianchi"
    assert rows[0]["needs_human_review"] == "false"
    assert rows[0]["confidence"] == "0.85"
    assert rows[0]["fallback_reason"] == ""
    assert rows[1]["employee_name"] == ""
    assert rows[1]["start_date"] == ""
    assert rows[1]["needs_human_review"] == "true"
    assert rows[1]["summary"] == 'Messaggio da classificare: «richiesta con "virgolette", virgola».'
    assert rows[1]["confidence"] == "0.25"


def test_write_csv_uses_committed_column_order(tmp_path):
    path = write_csv([ticket()], tmp_path / "tickets.csv")
    header = path.read_text(encoding="utf-8").splitlines()[0]
    assert header == ",".join(TICKET_FIELDS)


def test_write_jsonl_one_object_per_line(tmp_path):
    tickets = [ticket(), ticket("0002", employee="Marco Rossi", category="malattia")]
    path = write_jsonl(tickets, tmp_path / "tickets.jsonl")
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    first = json.loads(lines[0])
    assert list(first) == list(TICKET_FIELDS)
    assert first["employee_name"] == "Giulia Bianchi"
    assert first["needs_human_review"] is False
    assert first["confidence"] == 0.85
    assert first["fallback_reason"] is None
    assert json.loads(lines[1])["category"] == "malattia"


def test_jsonl_keeps_italian_characters_unescaped(tmp_path):
    path = write_jsonl([ticket(summary="Perché è così")], tmp_path / "tickets.jsonl")
    assert "Perché è così" in path.read_text(encoding="utf-8")


def test_render_table_contains_rows_and_flags():
    table = render_table(
        [
            ticket(),
            ticket("0002", employee="Anna Verdi", category="permesso", review=True, confidence=0.5),
        ]
    )
    lines = table.splitlines()
    assert lines[0].startswith("id")
    assert set(lines[1]) <= {"-", " "}
    assert "0001" in lines[2]
    assert "Giulia Bianchi" in lines[2]
    assert lines[2].split()[-3:] == ["no", "rules", "0.85"]
    assert lines[3].split()[-3:] == ["yes", "rules", "0.50"]


def test_render_table_truncates_long_cells():
    table = render_table([ticket(employee="Massimiliano Della Rovere Ventimiglia")])
    assert "Massimiliano Della.." in table


def test_render_summary_footer_counts():
    tickets = [
        ticket(),
        ticket("0002", category="malattia", priority="urgent", review=True, engine="llm"),
    ]
    summary = render_summary(tickets, today=TODAY, engine="rules")
    assert "2 emails | 1 need review | engine: rules (offline) | today: 2026-02-16" in summary
    assert "by category: ferie=1, malattia=1" in summary
    assert "by priority: normal=1, urgent=1" in summary
    assert "llm fallback" not in summary


def test_render_summary_reports_fallbacks():
    tickets = [ticket(engine="rules", fallback_reason="llm fallback: HTTP 500")]
    summary = render_summary(tickets, today=TODAY, engine="llm")
    assert "engine: llm with rule fallback" in summary
    assert "llm fallbacks: 1 -> rule engine" in summary


def test_render_summary_handles_empty_list():
    assert render_summary([], today=TODAY, engine="rules").startswith("no tickets")


def test_render_summary_markdown_structure_and_escaping():
    tickets = [
        ticket(),
        ticket(
            "0002",
            employee=None,
            category="altro",
            priority="low",
            start=None,
            end=None,
            summary="Domanda su A | B",
            review=True,
            rationale="Revisione umana consigliata.",
        ),
    ]
    markdown = render_summary_markdown(
        tickets, today=TODAY, engine="rules", input_label="examples/inbox"
    )
    assert markdown.startswith("# Triage summary")
    assert "- Input: `examples/inbox`" in markdown
    assert "- Emails processed: 2" in markdown
    assert "- Reference date (`--today`): 2026-02-16" in markdown
    assert "- Engine: rules (offline)" in markdown
    assert "- Tickets needing human review: 1" in markdown
    assert "| ferie | 1 |" in markdown
    assert "| altro | 1 |" in markdown
    assert "| urgent | 0 |" in markdown
    row_0001 = (
        "| 0001 | Giulia Bianchi | ferie | normal | 2026-03-03 | 2026-03-07 | no | rules | 0.85 |"
    )
    assert row_0001 in markdown
    assert "Domanda su A \\| B" in markdown
    assert "| 0002 | - | altro | low | - | - | yes | rules |" in markdown


def test_write_outputs_creates_three_files(tmp_path):
    tickets = [ticket()]
    paths = write_outputs(
        tickets, tmp_path / "result", today=TODAY, engine="rules", input_label="inbox"
    )
    assert [path.name for path in paths] == ["tickets.csv", "tickets.jsonl", "summary.md"]
    assert all(path.is_file() for path in paths)
    csv_path, jsonl_path, summary_path = paths
    assert csv_path.read_text(encoding="utf-8").startswith("id,received_at,employee_name")
    assert json.loads(jsonl_path.read_text(encoding="utf-8").strip())["id"] == "0001"
    assert summary_path.read_text(encoding="utf-8").startswith("# Triage summary")
