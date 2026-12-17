"""Rule engine: category keywords, priority, employee names, review flags."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from conftest import TODAY, make_mail

from hr_mail_triage.rules import (
    classify_category,
    detect_priority,
    extract_employee_name,
    triage_rules,
)
from hr_mail_triage.textutil import fold, strip_quoted


@pytest.mark.parametrize(
    ("expected", "text"),
    [
        ("ferie", "Vorrei richiedere le ferie per la settimana di Pasqua."),
        ("ferie", "Richiesta giorni di ferie dal 6 al 10 luglio."),
        ("malattia", "Sono in malattia, il certificato medico è stato inviato."),
        ("malattia", "Vi comunico la mia assenza per malattia."),
        ("permesso", "Chiedo un permesso di 2 ore per una visita medica."),
        ("permesso", "Devo usufruire di un permesso retribuito ai sensi della Legge 104."),
        ("cedolino", "Non trovo il cedolino di febbraio nella piattaforma."),
        ("cedolino", "La busta paga di gennaio riporta una trattenuta strana."),
        ("contratto", "Vorrei informazioni sul rinnovo del mio contratto."),
        ("contratto", "Ho ricevuto la lettera di assunzione, posso firmarla?"),
        ("rimborso", "Vi invio la nota spese per la trasferta di Roma."),
        ("rimborso", "Quando verrà pagato il rimborso spese?"),
        ("altro", "Buongiorno, avete un numero di telefono da chiamare?"),
        ("altro", "Grazie per le informazioni, a presto."),
    ],
)
def test_classify_category(expected, text):
    category, score, hits = classify_category(fold(text))
    assert category == expected
    if expected == "altro":
        assert score == 0.0
        assert hits == []
    else:
        assert score > 0.0
        assert hits


def test_classify_category_picks_highest_score():
    # "rimborso spese mediche" mentions "spese" (rimborso) and "mediche" (not malattia)
    category, _score, _hits = classify_category(fold("Chiedo il rimborso spese mediche."))
    assert category == "rimborso"


def test_accent_and_case_insensitive_keywords():
    category, _score, _hits = classify_category(fold("Richiesta FERIE e PERMESSI"))
    assert category in {"ferie", "permesso"}


@pytest.mark.parametrize(
    ("text", "category", "start", "expected", "explicit"),
    [
        ("Vi chiedo un sollecito urgente, entro oggi.", "cedolino", None, "urgent", True),
        ("Serve un intervento improrogabile.", "altro", None, "urgent", True),
        ("La scadenza del contratto è il 31/03/2026.", "contratto", None, "high", True),
        ("Non è urgente, nessuna fretta.", "ferie", None, "low", True),
        ("Rispondete quando possibile.", "ferie", None, "low", True),
        ("Non è urgente ma importante: la scadenza è vicina.", "contratto", None, "high", True),
        ("Richiesta standard senza particolari scadenze.", "ferie", None, "normal", False),
        # date-based bump only for absence categories starting soon
        ("", "malattia", TODAY, "high", False),
        ("", "malattia", TODAY - timedelta(days=2), "high", False),
        ("", "malattia", TODAY - timedelta(days=30), "normal", False),
        ("", "ferie", TODAY + timedelta(days=2), "high", False),
        ("", "ferie", TODAY + timedelta(days=10), "normal", False),
        ("", "permesso", TODAY + timedelta(days=1), "high", False),
        ("", "rimborso", TODAY, "normal", False),
    ],
)
def test_detect_priority(text, category, start, expected, explicit):
    priority, used_keyword = detect_priority(fold(text), category, start, TODAY)
    assert priority == expected
    assert used_keyword is explicit


def test_low_phrase_is_masked_before_urgency_scan():
    priority, explicit = detect_priority(
        fold("Non è urgente, non c'è fretta."), "ferie", None, TODAY
    )
    assert (priority, explicit) == ("low", True)


@pytest.mark.parametrize(
    ("sender", "body", "expected"),
    [
        ("Giulia Bianchi <giulia.bianchi@example.com>", "", "Giulia Bianchi"),
        ('"Anna Verdi" <anna.verdi@example.com>', "", "Anna Verdi"),
        ("M. Neri <m.neri@example.com>", "Buongiorno, avrei un'informazione.\nGrazie.", None),
        ("Risorse Umane <hr@example.com>", "Grazie.", None),
        ("", "Buongiorno,\nsono Anna Verdi del reparto Logistica.\nGrazie.", "Anna Verdi"),
        (
            "hr@example.com",
            "Buongiorno,\nresto in attesa.\nCordiali saluti,\nPaolo Marino",
            "Paolo Marino",
        ),
        (
            "marco.rossi@example.com",
            "Buongiorno,\nsono in malattia da oggi.\nGrazie,\nMarco Rossi",
            "Marco Rossi",
        ),
        ("", "Buongiorno,\nsono in malattia da oggi.\nGrazie.", None),
    ],
)
def test_extract_employee_name(sender, body, expected):
    assert extract_employee_name(sender, body) == expected


def test_triage_rules_basic_ticket():
    mail = make_mail(
        "Buongiorno,\nvorrei 5 giorni di ferie dal 3 al 7 marzo 2026.\nGrazie,\nGiulia Bianchi",
        subject="Richiesta ferie",
        msg_id="ferie-1",
    )
    ticket = triage_rules(mail, TODAY)
    assert ticket.id == "ferie-1"
    assert ticket.engine == "rules"
    assert ticket.fallback_reason is None
    assert ticket.category == "ferie"
    assert ticket.priority == "normal"
    assert ticket.employee_name == "Giulia Bianchi"
    assert ticket.start_date == "2026-03-03"
    assert ticket.end_date == "2026-03-07"
    assert ticket.needs_human_review is False
    assert ticket.summary == "Richiesta ferie dal 3 marzo 2026 al 7 marzo 2026."
    assert 0.20 <= ticket.confidence <= 0.90
    assert "Nessuna revisione necessaria" in ticket.review_rationale


def test_urgent_keyword_sets_priority():
    mail = make_mail(
        "Buongiorno, è urgente: lo stipendio non è stato pagato.\nGrazie,\nChiara Lombardi",
        subject="URGENTE stipendio",
        sender="Chiara Lombardi <chiara.lombardi@example.com>",
    )
    ticket = triage_rules(mail, TODAY)
    assert ticket.priority == "urgent"
    assert ticket.category == "cedolino"


def test_unknown_request_needs_review():
    mail = make_mail(
        "Buongiorno,\navrei bisogno di un'informazione generica.\nGrazie.",
        subject="Informazioni",
        sender="M. Neri <m.neri@example.com>",
    )
    ticket = triage_rules(mail, TODAY)
    assert ticket.category == "altro"
    assert ticket.needs_human_review is True
    assert ticket.employee_name is None
    assert ticket.confidence < 0.60
    assert "Revisione umana consigliata" in ticket.review_rationale
    assert "categoria non riconosciuta" in ticket.review_rationale
    assert "dipendente non identificato" in ticket.review_rationale
    assert ticket.summary.startswith("Messaggio da classificare: «")


def test_absence_without_dates_needs_review():
    mail = make_mail(
        "Buongiorno,\nchiedo un permesso per una visita medica, "
        "vi aggiorno sulle date.\nGrazie,\nAnna Verdi",
        sender="Anna Verdi <anna.verdi@example.com>",
    )
    ticket = triage_rules(mail, TODAY)
    assert ticket.category == "permesso"
    assert ticket.start_date is None
    assert ticket.needs_human_review is True
    assert "date non trovate" in ticket.review_rationale


def test_other_category_does_not_require_dates():
    mail = make_mail(
        "Buongiorno,\nnon trovo il cedolino di gennaio.\nGrazie,\nLuca Ferrari",
        sender="Luca Ferrari <luca.ferrari@example.com>",
    )
    ticket = triage_rules(mail, TODAY)
    assert ticket.category == "cedolino"
    assert ticket.start_date is None
    assert ticket.needs_human_review is False


def test_quoted_reply_is_ignored():
    body = (
        "Buongiorno,\nchiedo ferie dal 3 al 7 marzo.\nGrazie,\nGiulia Bianchi\n\n"
        "Il giorno lun 2 feb 2026 ha scritto:\n"
        "> Sono in malattia, certificato medico allegato, permesso retribuito, rimborso spese.\n"
    )
    mail = make_mail(body, sender="Giulia Bianchi <giulia.bianchi@example.com>")
    ticket = triage_rules(mail, TODAY)
    assert ticket.category == "ferie"
    assert ticket.start_date == "2026-03-03"


def test_strip_quoted_only_keeps_new_text():
    text = "Prima riga\n> citazione\nSeconda riga\n-----Original Message-----\nVecchio testo"
    assert strip_quoted(text) == "Prima riga\nSeconda riga"


def test_confidence_bounds():
    strong = make_mail(
        "Sono in malattia, certificato medico allegato, "
        "dal 16/02/2026 al 18/02/2026.\nGrazie,\nMarco Rossi",
        subject="Malattia",
        sender="Marco Rossi <marco.rossi@example.com>",
    )
    weak = make_mail("Buongiorno,\nqualsiasi cosa.\nGrazie.", sender="")
    strong_ticket = triage_rules(strong, TODAY)
    weak_ticket = triage_rules(weak, TODAY)
    assert strong_ticket.confidence <= 0.90
    assert weak_ticket.confidence >= 0.20
    assert strong_ticket.confidence > weak_ticket.confidence
    assert weak_ticket.needs_human_review is True


def test_today_argument_changes_relative_dates():
    mail = make_mail("Chiedo un permesso lunedì prossimo.\nGrazie,\nAnna Verdi")
    first = triage_rules(mail, date(2026, 2, 16))
    second = triage_rules(mail, date(2026, 3, 2))
    assert first.start_date == "2026-02-23"
    assert second.start_date == "2026-03-09"
