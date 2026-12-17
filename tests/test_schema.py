"""Schema validation for LLM payloads and Ticket serialisation."""

from __future__ import annotations

import json

import pytest

from hr_mail_triage.models import (
    CATEGORIES,
    PRIORITIES,
    TICKET_FIELDS,
    SchemaError,
    Ticket,
    validate_llm_payload,
)


def valid_payload(**overrides):
    payload = {
        "employee_name": "Giulia Bianchi",
        "category": "ferie",
        "priority": "normal",
        "start_date": "2026-03-03",
        "end_date": "2026-03-07",
        "summary": "Richiesta ferie dal 3 al 7 marzo 2026.",
        "needs_human_review": False,
        "review_rationale": "Categoria chiara, date e dipendente presenti.",
        "confidence": 0.9,
    }
    payload.update(overrides)
    return payload


def test_valid_payload_is_normalised():
    result = validate_llm_payload(valid_payload())
    assert list(result) == [
        "employee_name",
        "category",
        "priority",
        "start_date",
        "end_date",
        "summary",
        "needs_human_review",
        "review_rationale",
        "confidence",
    ]
    assert result["confidence"] == 0.9
    assert result["category"] in CATEGORIES
    assert result["priority"] in PRIORITIES


def test_only_required_fields_are_enough():
    result = validate_llm_payload(
        {
            "category": "altro",
            "priority": "low",
            "summary": "Messaggio generico.",
            "needs_human_review": True,
            "review_rationale": "Categoria non riconosciuta.",
        }
    )
    assert result["employee_name"] is None
    assert result["start_date"] is None
    assert result["end_date"] is None
    assert result["confidence"] == 0.75


def test_empty_employee_name_becomes_none():
    result = validate_llm_payload(valid_payload(employee_name="   "))
    assert result["employee_name"] is None


def test_single_start_date_fills_end_date():
    result = validate_llm_payload(valid_payload(end_date=None))
    assert result["end_date"] == "2026-03-03"


def test_summary_whitespace_is_collapsed_and_truncated():
    result = validate_llm_payload(valid_payload(summary="  Ferie   dal 3\n al 7 marzo.  "))
    assert result["summary"] == "Ferie dal 3 al 7 marzo."
    long_summary = validate_llm_payload(valid_payload(summary="parola " * 100))
    assert len(long_summary["summary"]) == 200


@pytest.mark.parametrize("payload", ["not a dict", [], None, 42])
def test_non_object_is_rejected(payload):
    with pytest.raises(SchemaError, match="JSON object"):
        validate_llm_payload(payload)


def test_unknown_key_is_rejected():
    with pytest.raises(SchemaError, match="unexpected key"):
        validate_llm_payload(valid_payload(notes="extra"))


@pytest.mark.parametrize("field", ["category", "priority", "summary", "needs_human_review"])
def test_missing_required_key_is_rejected(field):
    payload = valid_payload()
    del payload[field]
    with pytest.raises(SchemaError, match="missing required key"):
        validate_llm_payload(payload)


@pytest.mark.parametrize(
    ("field", "value", "match"),
    [
        ("category", "ferie estive", "category"),
        ("category", 3, "category"),
        ("priority", "critical", "priority"),
        ("priority", None, "priority"),
        ("start_date", "03/03/2026", "ISO date"),
        ("end_date", "2026-02-30", "real calendar date"),
        ("start_date", 20260303, "ISO date"),
        ("end_date", "2026-03-01", "earlier"),
        ("summary", "", "non-empty"),
        ("summary", 12, "non-empty"),
        ("needs_human_review", "false", "boolean"),
        ("needs_human_review", 1, "boolean"),
        ("review_rationale", None, "string"),
        ("confidence", 1.5, "between 0 and 1"),
        ("confidence", -0.1, "between 0 and 1"),
        ("confidence", "high", "number"),
        ("confidence", True, "number"),
        ("employee_name", ["Giulia"], "string or null"),
    ],
)
def test_invalid_field_values(field, value, match):
    with pytest.raises(SchemaError, match=match):
        validate_llm_payload(valid_payload(**{field: value}))


def test_end_date_without_start_date_is_rejected():
    with pytest.raises(SchemaError, match="requires 'start_date'"):
        validate_llm_payload(valid_payload(start_date=None))


def test_review_needs_a_rationale():
    with pytest.raises(SchemaError, match="review_rationale"):
        validate_llm_payload(valid_payload(needs_human_review=True, review_rationale="  "))


def test_confidence_bounds_are_accepted():
    assert validate_llm_payload(valid_payload(confidence=0))["confidence"] == 0.0
    assert validate_llm_payload(valid_payload(confidence=1))["confidence"] == 1.0
    assert validate_llm_payload(valid_payload(confidence=0.876))["confidence"] == 0.88


def test_ticket_round_trip():
    ticket = Ticket(
        id="0001",
        received_at="2026-02-16T09:12:00+01:00",
        employee_name="Giulia Bianchi",
        category="ferie",
        priority="normal",
        start_date="2026-03-03",
        end_date="2026-03-07",
        summary="Richiesta ferie.",
        needs_human_review=False,
        review_rationale="Nessuna revisione necessaria.",
        engine="rules",
        confidence=0.85,
    )
    data = ticket.to_dict()
    assert tuple(data) == TICKET_FIELDS
    assert data["fallback_reason"] is None
    assert data["needs_human_review"] is False
    assert json.loads(ticket.to_json()) == data
    assert "è" in Ticket(**{**data, "summary": "è"}).to_json()
