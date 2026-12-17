"""Shared fixtures and helpers. Tests never touch the network."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from hr_mail_triage.mail import EmailMessage

REPO_ROOT = Path(__file__).resolve().parents[1]
INBOX = REPO_ROOT / "examples" / "inbox"
OUTPUT_EXAMPLE = REPO_ROOT / "examples" / "output"
TODAY = date(2026, 2, 16)  # a Monday


def make_mail(
    body: str,
    *,
    subject: str = "",
    sender: str = "Giulia Bianchi <giulia.bianchi@example.com>",
    msg_id: str = "test-email",
    received_at: str = "2026-02-16T09:00:00+01:00",
) -> EmailMessage:
    return EmailMessage(
        id=msg_id,
        source_path=f"/tmp/{msg_id}.eml",
        sender=sender,
        subject=subject,
        received_at=received_at,
        body=body,
    )


@pytest.fixture
def today() -> date:
    return TODAY
