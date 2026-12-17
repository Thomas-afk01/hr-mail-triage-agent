"""Domain model and schema validation for triage tickets."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from datetime import date
from typing import Any

CATEGORIES: tuple[str, ...] = (
    "ferie",
    "malattia",
    "permesso",
    "cedolino",
    "contratto",
    "rimborso",
    "altro",
)
PRIORITIES: tuple[str, ...] = ("low", "normal", "high", "urgent")
ENGINES: tuple[str, ...] = ("rules", "llm")

TICKET_FIELDS: tuple[str, ...] = (
    "id",
    "received_at",
    "employee_name",
    "category",
    "priority",
    "start_date",
    "end_date",
    "summary",
    "needs_human_review",
    "review_rationale",
    "engine",
    "confidence",
    "fallback_reason",
)

# Keys the LLM may return. Anything else is rejected so schema drift surfaces early.
LLM_FIELDS: frozenset[str] = frozenset(
    {
        "employee_name",
        "category",
        "priority",
        "start_date",
        "end_date",
        "summary",
        "needs_human_review",
        "review_rationale",
        "confidence",
    }
)
LLM_REQUIRED: frozenset[str] = frozenset(
    {"category", "priority", "summary", "needs_human_review", "review_rationale"}
)
DEFAULT_LLM_CONFIDENCE = 0.75
MAX_SUMMARY_CHARS = 200
MAX_RATIONALE_CHARS = 400
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class SchemaError(ValueError):
    """Raised when a ticket payload does not match the expected schema."""


@dataclass(frozen=True)
class Ticket:
    id: str
    received_at: str
    employee_name: str | None
    category: str
    priority: str
    start_date: str | None
    end_date: str | None
    summary: str
    needs_human_review: bool
    review_rationale: str
    engine: str
    confidence: float
    fallback_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "received_at": self.received_at,
            "employee_name": self.employee_name,
            "category": self.category,
            "priority": self.priority,
            "start_date": self.start_date,
            "end_date": self.end_date,
            "summary": self.summary,
            "needs_human_review": self.needs_human_review,
            "review_rationale": self.review_rationale,
            "engine": self.engine,
            "confidence": round(float(self.confidence), 2),
            "fallback_reason": self.fallback_reason,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)


def _validate_iso_date(value: Any, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not _ISO_DATE_RE.match(value):
        raise SchemaError(f"'{field}' must be an ISO date (YYYY-MM-DD) or null, got {value!r}")
    try:
        date.fromisoformat(value)
    except ValueError as exc:
        raise SchemaError(f"'{field}' is not a real calendar date: {value!r}") from exc
    return value


def validate_llm_payload(payload: Any) -> dict[str, Any]:
    """Validate and normalise the JSON object returned by the LLM engine."""
    if not isinstance(payload, dict):
        raise SchemaError("response must be a JSON object")

    extra = sorted(set(payload) - LLM_FIELDS)
    if extra:
        raise SchemaError("unexpected key(s): " + ", ".join(extra))
    missing = sorted(LLM_REQUIRED - set(payload))
    if missing:
        raise SchemaError("missing required key(s): " + ", ".join(missing))

    category = payload["category"]
    if not isinstance(category, str) or category not in CATEGORIES:
        raise SchemaError("'category' must be one of: " + ", ".join(CATEGORIES))

    priority = payload["priority"]
    if not isinstance(priority, str) or priority not in PRIORITIES:
        raise SchemaError("'priority' must be one of: " + ", ".join(PRIORITIES))

    employee_name = payload.get("employee_name")
    if employee_name is not None:
        if not isinstance(employee_name, str):
            raise SchemaError("'employee_name' must be a string or null")
        employee_name = " ".join(employee_name.split()) or None

    start_date = _validate_iso_date(payload.get("start_date"), "start_date")
    end_date = _validate_iso_date(payload.get("end_date"), "end_date")
    if end_date is not None and start_date is None:
        raise SchemaError("'end_date' requires 'start_date'")
    if start_date is not None and end_date is None:
        end_date = start_date
    if start_date is not None and end_date is not None and end_date < start_date:
        raise SchemaError("'end_date' must not be earlier than 'start_date'")

    summary = payload["summary"]
    if not isinstance(summary, str) or not summary.strip():
        raise SchemaError("'summary' must be a non-empty string")
    summary = " ".join(summary.split())[:MAX_SUMMARY_CHARS]

    needs_review = payload["needs_human_review"]
    if not isinstance(needs_review, bool):
        raise SchemaError("'needs_human_review' must be a boolean")

    rationale = payload["review_rationale"]
    if not isinstance(rationale, str):
        raise SchemaError("'review_rationale' must be a string")
    rationale = " ".join(rationale.split())[:MAX_RATIONALE_CHARS]
    if needs_review and not rationale:
        raise SchemaError("'review_rationale' must explain why review is needed")

    confidence = payload.get("confidence", DEFAULT_LLM_CONFIDENCE)
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
        raise SchemaError("'confidence' must be a number between 0 and 1")
    if not math.isfinite(confidence) or not 0.0 <= float(confidence) <= 1.0:
        raise SchemaError("'confidence' must be between 0 and 1")

    return {
        "employee_name": employee_name,
        "category": category,
        "priority": priority,
        "start_date": start_date,
        "end_date": end_date,
        "summary": summary,
        "needs_human_review": needs_review,
        "review_rationale": rationale,
        "confidence": round(float(confidence), 2),
    }
