"""End-to-end pipeline: demo inbox, fallback behaviour, .eml/.txt loading."""

from __future__ import annotations

from email.message import EmailMessage as MIMEMessage

import pytest
from conftest import INBOX, OUTPUT_EXAMPLE, TODAY, make_mail

from hr_mail_triage.llm import LLMError
from hr_mail_triage.mail import (
    EmailLoadError,
    discover_files,
    html_to_text,
    load_email,
    load_emails,
)
from hr_mail_triage.output import write_outputs
from hr_mail_triage.rules import triage_rules
from hr_mail_triage.triage import run_pipeline, triage_one

# Expected results of the offline demo run with --today 2026-02-16.
EXPECTED_DEMO = [
    ("0001-ferie-marzo", "Giulia Bianchi", "ferie", "normal", "2026-03-03", "2026-03-07", False),
    (
        "0002-malattia-certificato",
        "Marco Rossi",
        "malattia",
        "high",
        "2026-02-16",
        "2026-02-18",
        False,
    ),
    (
        "0003-permesso-legge104",
        "Anna Verdi",
        "permesso",
        "normal",
        "2026-02-23",
        "2026-02-23",
        False,
    ),
    ("0004-cedolino-gennaio", "Luca Ferrari", "cedolino", "low", None, None, False),
    (
        "0005-contratto-rinnovo",
        "Francesca Romano",
        "contratto",
        "high",
        "2026-03-31",
        "2026-03-31",
        False,
    ),
    (
        "0006-rimborso-trasferta",
        "Davide Colombo",
        "rimborso",
        "normal",
        "2026-02-10",
        "2026-02-10",
        False,
    ),
    ("0007-ferie-ponte-maggio", "Paolo Marino", "ferie", "low", "2026-04-29", "2026-05-05", False),
    (
        "0008-sollecito-stipendio",
        "Chiara Lombardi",
        "cedolino",
        "urgent",
        "2026-01-27",
        "2026-01-27",
        False,
    ),
    ("0009-richiesta-generica", None, "altro", "low", None, None, True),
    (
        "0010-permesso-visita-medica",
        "Stefano Greco",
        "permesso",
        "normal",
        "2026-02-24",
        "2026-02-24",
        False,
    ),
]


def test_demo_inbox_has_at_least_eight_emails():
    files = discover_files(INBOX)
    assert len(files) >= 8
    assert all(path.suffix == ".eml" for path in files)


def test_offline_run_on_demo_inbox():
    tickets = run_pipeline(INBOX, TODAY, engine="rules")
    assert len(tickets) == len(EXPECTED_DEMO) == 10
    assert [
        (
            ticket.id,
            ticket.employee_name,
            ticket.category,
            ticket.priority,
            ticket.start_date,
            ticket.end_date,
            ticket.needs_human_review,
        )
        for ticket in tickets
    ] == EXPECTED_DEMO
    assert all(ticket.engine == "rules" for ticket in tickets)
    assert all(ticket.fallback_reason is None for ticket in tickets)
    assert all(0.2 <= ticket.confidence <= 0.9 for ticket in tickets)
    assert sum(ticket.needs_human_review for ticket in tickets) == 1


def test_demo_tickets_cover_every_category():
    tickets = run_pipeline(INBOX, TODAY, engine="rules")
    assert {ticket.category for ticket in tickets} == {
        "ferie",
        "malattia",
        "permesso",
        "cedolino",
        "contratto",
        "rimborso",
        "altro",
    }


def test_committed_example_output_is_current(tmp_path):
    tickets = run_pipeline(INBOX, TODAY, engine="rules")
    write_outputs(tickets, tmp_path, today=TODAY, engine="rules", input_label="examples/inbox")
    for name in ("tickets.csv", "tickets.jsonl", "summary.md"):
        committed = (OUTPUT_EXAMPLE / name).read_text(encoding="utf-8")
        fresh = (tmp_path / name).read_text(encoding="utf-8")
        assert fresh == committed, f"examples/output/{name} is stale; regenerate the demo output"


def test_single_file_input(tmp_path):
    source = INBOX / "0001-ferie-marzo.eml"
    tickets = run_pipeline(source, TODAY, engine="rules")
    assert len(tickets) == 1
    assert tickets[0].id == "0001-ferie-marzo"
    assert tickets[0].start_date == "2026-03-03"


def test_committed_csv_columns(tmp_path):
    rows = (OUTPUT_EXAMPLE / "tickets.csv").read_text(encoding="utf-8").splitlines()
    assert rows[0] == (
        "id,received_at,employee_name,category,priority,start_date,end_date,summary,"
        "needs_human_review,review_rationale,engine,confidence,fallback_reason"
    )
    assert len(rows) == 11


def test_load_eml_headers_and_body():
    mail = load_email(INBOX / "0001-ferie-marzo.eml")
    assert mail.id == "0001-ferie-marzo"
    assert mail.sender == "Giulia Bianchi <giulia.bianchi@example.com>"
    assert mail.subject == "Richiesta ferie dal 3 al 7 marzo"
    assert mail.received_at == "2026-02-16T09:12:00+01:00"
    assert "5 giorni di ferie" in mail.body
    assert "\r" not in mail.body


def test_load_eml_quoted_printable_body(tmp_path):
    message = MIMEMessage()
    message["From"] = "Luca Ferrari <luca.ferrari@example.com>"
    message["Subject"] = "Cedolino"
    message["Date"] = "Tue, 17 Feb 2026 08:20:00 +0100"
    message.set_content("Perché il cedolino non è visibile?", cte="quoted-printable")
    path = tmp_path / "qp.eml"
    path.write_bytes(message.as_bytes())
    mail = load_email(path)
    assert "Perché il cedolino non è visibile?" in mail.body


def test_load_eml_html_only(tmp_path):
    message = MIMEMessage()
    message["From"] = "Anna Verdi <anna.verdi@example.com>"
    message["Subject"] = "Permesso"
    message["Date"] = "Mon, 16 Feb 2026 10:30:00 +0100"
    message.set_content(
        "<html><body><p>Chiedo un <b>permesso</b>.</p><p>Grazie,<br>Anna Verdi</p></body></html>",
        subtype="html",
    )
    path = tmp_path / "html.eml"
    path.write_bytes(message.as_bytes())
    mail = load_email(path)
    assert "Chiedo un permesso." in mail.body
    assert "Anna Verdi" in mail.body
    assert "<" not in mail.body
    ticket = triage_rules(mail, TODAY)
    assert ticket.category == "permesso"
    assert ticket.employee_name == "Anna Verdi"


def test_load_eml_without_date_uses_file_mtime(tmp_path):
    path = tmp_path / "nodate.eml"
    path.write_text(
        "From: Marco Rossi <marco.rossi@example.com>\nSubject: Malattia\n\nSono in malattia.\n",
        encoding="utf-8",
    )
    mail = load_email(path)
    assert mail.received_at
    assert "T" in mail.received_at


def test_load_txt_email(tmp_path):
    path = tmp_path / "nota.txt"
    path.write_text(
        "Buongiorno,\nchiedo un rimborso spese per la trasferta di Roma.\n"
        "Grazie,\nDavide Colombo\n",
        encoding="utf-8",
    )
    mail = load_email(path)
    assert mail.subject == ""
    assert mail.sender == ""
    assert mail.received_at
    ticket = triage_rules(mail, TODAY)
    assert ticket.category == "rimborso"
    assert ticket.employee_name == "Davide Colombo"


def test_html_to_text_strips_scripts_and_styles():
    markup = "<style>p{color:red}</style><script>alert(1)</script><p>Ciao &amp; saluti</p>"
    assert html_to_text(markup) == "Ciao & saluti"


def test_discover_files_ignores_other_files(tmp_path):
    (tmp_path / "b.eml").write_text("Subject: B\n\nciao\n", encoding="utf-8")
    (tmp_path / "a.txt").write_text("ciao\n", encoding="utf-8")
    (tmp_path / "notes.md").write_text("ignored", encoding="utf-8")
    (tmp_path / ".hidden.eml").write_text("Subject: H\n\nciao\n", encoding="utf-8")
    sub = tmp_path / "nested"
    sub.mkdir()
    (sub / "c.eml").write_text("Subject: C\n\nciao\n", encoding="utf-8")
    names = [path.name for path in discover_files(tmp_path)]
    assert names == ["a.txt", "b.eml"]


def test_discover_files_rejects_unknown_extension(tmp_path):
    path = tmp_path / "notes.md"
    path.write_text("x", encoding="utf-8")
    with pytest.raises(EmailLoadError, match="unsupported"):
        discover_files(path)


def test_discover_files_missing_path(tmp_path):
    with pytest.raises(FileNotFoundError):
        discover_files(tmp_path / "missing")


def test_duplicate_stems_get_unique_ids(tmp_path):
    first = tmp_path / "one"
    second = tmp_path / "two"
    first.mkdir()
    second.mkdir()
    (first / "mail.eml").write_text("Subject: A\n\nciao\n", encoding="utf-8")
    (second / "mail.eml").write_text("Subject: B\n\nciao\n", encoding="utf-8")
    mails = load_emails([first / "mail.eml", second / "mail.eml"])
    assert [mail.id for mail in mails] == ["mail", "mail-2"]


class FakeClient:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.calls = 0

    def triage(self, mail, today):
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.result


VALID_PAYLOAD = {
    "employee_name": "Giulia Bianchi",
    "category": "ferie",
    "priority": "normal",
    "start_date": "2026-03-03",
    "end_date": "2026-03-07",
    "summary": "Richiesta ferie dal 3 al 7 marzo 2026.",
    "needs_human_review": False,
    "review_rationale": "Categoria chiara, date e dipendente presenti.",
    "confidence": 0.92,
}


def test_llm_engine_success():
    mail = make_mail("Vorrei ferie dal 3 al 7 marzo.\nGrazie,\nGiulia Bianchi", msg_id="m1")
    client = FakeClient(result=VALID_PAYLOAD)
    ticket = triage_one(mail, TODAY, engine="llm", llm_client=client)
    assert client.calls == 1
    assert ticket.engine == "llm"
    assert ticket.fallback_reason is None
    assert ticket.id == "m1"
    assert ticket.received_at == mail.received_at
    assert ticket.start_date == "2026-03-03"
    assert ticket.confidence == 0.92
    assert ticket.summary == VALID_PAYLOAD["summary"]


def test_llm_error_falls_back_to_rules():
    mail = make_mail(
        "Sono in malattia dal 16/02/2026 al 18/02/2026.\nGrazie,\nMarco Rossi",
        sender="Marco Rossi <marco.rossi@example.com>",
        msg_id="m2",
    )
    client = FakeClient(error=LLMError("HTTP 503 from https://llm.example.invalid/v1/chat/completions"))
    ticket = triage_one(mail, TODAY, engine="llm", llm_client=client)
    expected = triage_rules(mail, TODAY)
    assert client.calls == 1
    assert ticket.engine == "rules"
    assert ticket.fallback_reason is not None
    assert ticket.fallback_reason.startswith("llm fallback: HTTP 503")
    assert ticket.category == expected.category == "malattia"
    assert ticket.priority == expected.priority == "high"
    assert ticket.start_date == "2026-02-16"
    assert ticket.employee_name == "Marco Rossi"


def test_invalid_client_payload_also_falls_back():
    mail = make_mail("Chiedo ferie.\nGrazie,\nGiulia Bianchi", msg_id="m3")
    client = FakeClient(result={"category": "boh", "priority": "normal"})
    ticket = triage_one(mail, TODAY, engine="llm", llm_client=client)
    assert ticket.engine == "rules"
    assert ticket.fallback_reason is not None
    assert "llm fallback:" in ticket.fallback_reason


def test_llm_engine_requires_client():
    mail = make_mail("ciao", msg_id="m4")
    with pytest.raises(ValueError, match="llm_client is required"):
        triage_one(mail, TODAY, engine="llm")


def test_unknown_engine_is_rejected():
    mail = make_mail("ciao", msg_id="m5")
    with pytest.raises(ValueError, match="unknown engine"):
        triage_one(mail, TODAY, engine="magic")


def test_fallback_reason_is_bounded():
    mail = make_mail("Chiedo ferie dal 3 al 7 marzo.\nGrazie,\nGiulia Bianchi", msg_id="m6")
    client = FakeClient(error=LLMError("x" * 1000))
    ticket = triage_one(mail, TODAY, engine="llm", llm_client=client)
    assert ticket.fallback_reason is not None
    assert len(ticket.fallback_reason) <= 300


def test_run_pipeline_with_llm_client():
    class AlwaysValid:
        def triage(self, mail, today):
            return VALID_PAYLOAD

    tickets = run_pipeline(INBOX, TODAY, engine="llm", llm_client=AlwaysValid())
    assert len(tickets) == 10
    assert all(ticket.engine == "llm" for ticket in tickets)
    assert all(ticket.fallback_reason is None for ticket in tickets)
