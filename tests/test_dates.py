"""Date extraction: Italian ranges, numeric formats, weekdays and relative words."""

from __future__ import annotations

from datetime import date

import pytest

from hr_mail_triage.dates import expand_year, extract_dates

MONDAY = date(2026, 2, 16)
TUESDAY = date(2026, 2, 17)


@pytest.mark.parametrize(
    ("text", "start", "end", "method"),
    [
        ("Vorrei ferie dal 3 al 7 marzo.", "2026-03-03", "2026-03-07", "range"),
        ("dal 3 al 7 marzo 2026", "2026-03-03", "2026-03-07", "range"),
        ("ferie dal 29 aprile al 5 maggio", "2026-04-29", "2026-05-05", "range"),
        ("ferie dal 28 dicembre al 3 gennaio", "2026-12-28", "2027-01-03", "range"),
        ("dal 3 marzo al 7 marzo 2026", "2026-03-03", "2026-03-07", "range"),
        ("dal 3 marzo al 7", "2026-03-03", "2026-03-07", "range"),
        ("periodo 3-7 marzo", "2026-03-03", "2026-03-07", "range"),
        ("dal 16/02/2026 al 18/02/2026", "2026-02-16", "2026-02-18", "range"),
        ("dal 16/02 al 18/02", "2026-02-16", "2026-02-18", "range"),
        ("assenza il 16/02/2026", "2026-02-16", "2026-02-16", "single"),
        ("assenza il 16-02-2026", "2026-02-16", "2026-02-16", "single"),
        ("assenza il 16.02.2026", "2026-02-16", "2026-02-16", "single"),
        ("assenza il 24/02", "2026-02-24", "2026-02-24", "single"),
        ("scadenza 2026-03-31", "2026-03-31", "2026-03-31", "single"),
        ("il 15 marzo 2026", "2026-03-15", "2026-03-15", "single"),
        ("lunedì prossimo", "2026-02-23", "2026-02-23", "weekday"),
        ("venerdì prossimo", "2026-02-20", "2026-02-20", "weekday"),
        ("prossimo martedì", "2026-02-17", "2026-02-17", "weekday"),
        ("lunedì", "2026-02-16", "2026-02-16", "weekday"),
        ("sono in malattia da oggi", "2026-02-16", "2026-02-16", "relative"),
        ("domani sarò assente", "2026-02-17", "2026-02-17", "relative"),
        ("dopodomani sarò assente", "2026-02-18", "2026-02-18", "relative"),
        ("la prossima settimana", "2026-02-23", "2026-02-27", "week"),
        ("nessuna data qui", None, None, None),
    ],
)
def test_extract_dates(text, start, end, method):
    result = extract_dates(text, MONDAY)
    assert (result.start, result.end, result.method) == (
        date.fromisoformat(start) if start else None,
        date.fromisoformat(end) if end else None,
        method,
    )


def test_found_property():
    assert extract_dates("il 3 marzo", MONDAY).found is True
    assert extract_dates("ciao", MONDAY).found is False


@pytest.mark.parametrize(
    ("text", "today", "start", "end"),
    [
        # month already passed this year -> next year
        ("ferie dal 3 al 7 marzo", date(2026, 11, 20), "2027-03-03", "2027-03-07"),
        ("il 15 marzo", date(2026, 11, 20), "2027-03-15", "2027-03-15"),
        # recent past is kept (sick leave that started two days ago)
        ("il 10 febbraio", date(2026, 2, 16), "2026-02-10", "2026-02-10"),
        # year boundary inside a range
        ("dal 20 dicembre al 6 gennaio", date(2026, 12, 15), "2026-12-20", "2027-01-06"),
        # Monday on a Tuesday resolves to the next Monday
        ("lunedì", TUESDAY, "2026-02-23", "2026-02-23"),
        ("lunedì prossimo", TUESDAY, "2026-02-23", "2026-02-23"),
    ],
)
def test_year_and_weekday_resolution(text, today, start, end):
    result = extract_dates(text, today)
    assert result.start == date.fromisoformat(start)
    assert result.end == date.fromisoformat(end)


@pytest.mark.parametrize(
    "text",
    [
        "31/02/2026",
        "il 31 febbraio",
        "nessuna data, solo il codice 104/92",
        "riferimento art. 5/2026",
        "codice pratica 12-34-5678",
        "oggi vi scrivo per un'informazione",
        "il protocollo 123456789012 è stato inviato",
        "L.104/92",
    ],
)
def test_invalid_or_noise_is_ignored(text):
    result = extract_dates(text, MONDAY)
    assert result.start is None
    assert result.end is None


def test_range_wins_over_reference_dates():
    text = "Il mio contratto scade il 31/03/2026 e sono in ferie dal 3 al 7 marzo."
    result = extract_dates(text, MONDAY)
    assert result.method == "range"
    assert (result.start, result.end) == (date(2026, 3, 3), date(2026, 3, 7))


def test_empty_text():
    assert extract_dates("", MONDAY).found is False
    assert extract_dates("   \n ", MONDAY).found is False


def test_expand_year():
    assert expand_year("26") == 2026
    assert expand_year("99") == 1999
    assert expand_year("2026") == 2026
