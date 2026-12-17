"""Triage orchestration: rules engine, optional LLM engine, and automatic fallback."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any, Protocol

from .llm import LLMError, ticket_from_llm
from .mail import EmailMessage, discover_files, load_emails
from .models import SchemaError, Ticket, validate_llm_payload
from .rules import triage_rules

MAX_FALLBACK_REASON_CHARS = 300


class LLMTriageClient(Protocol):
    def triage(self, mail: EmailMessage, today: date) -> dict[str, Any]: ...


def triage_one(
    mail: EmailMessage,
    today: date,
    *,
    engine: str = "rules",
    llm_client: LLMTriageClient | None = None,
) -> Ticket:
    """Triage a single email.

    With ``engine="llm"`` any LLM failure (transport, validation, repair retry) falls
    back to the rule engine; the returned ticket keeps ``engine="rules"`` and records
    the reason in ``fallback_reason``.
    """
    if engine == "llm":
        if llm_client is None:
            raise ValueError("llm_client is required when engine='llm'")
        try:
            payload = validate_llm_payload(llm_client.triage(mail, today))
            return ticket_from_llm(mail, payload)
        except (LLMError, SchemaError) as exc:
            reason = " ".join(str(exc).split()) or exc.__class__.__name__
            fallback = triage_rules(mail, today)
            return replace(
                fallback,
                engine="rules",
                fallback_reason=("llm fallback: " + reason)[:MAX_FALLBACK_REASON_CHARS],
            )
    if engine != "rules":
        raise ValueError(f"unknown engine: {engine!r}")
    return triage_rules(mail, today)


def triage_batch(
    mails: list[EmailMessage],
    today: date,
    *,
    engine: str = "rules",
    llm_client: LLMTriageClient | None = None,
) -> list[Ticket]:
    return [
        triage_one(mail, today, engine=engine, llm_client=llm_client) for mail in mails
    ]


def run_pipeline(
    input_path: str | Path,
    today: date,
    *,
    engine: str = "rules",
    llm_client: LLMTriageClient | None = None,
) -> list[Ticket]:
    """Discover, load and triage every email in a file or directory."""
    mails = load_emails(discover_files(Path(input_path)))
    return triage_batch(mails, today, engine=engine, llm_client=llm_client)
