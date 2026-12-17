"""Loading .eml and .txt emails into a small, engine-agnostic message object."""

from __future__ import annotations

import html
import re
from datetime import UTC, datetime
from email import policy
from email.message import EmailMessage as MIMEMessage
from email.parser import BytesParser
from email.utils import parsedate_to_datetime
from pathlib import Path

SUPPORTED_SUFFIXES = (".eml", ".txt")

_SCRIPT_STYLE_RE = re.compile(r"<(script|style)\b[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
_BREAK_RE = re.compile(r"<br\s*/?>|</p>|</div>|</li>|</tr>", re.IGNORECASE)
_TAG_RE = re.compile(r"<[^>]+>")
_ID_RE = re.compile(r"[^a-z0-9._-]+")


class EmailLoadError(ValueError):
    """Raised when an input file cannot be turned into an email."""


class EmailMessage:
    """A single inbound email, reduced to what the triage engines need."""

    __slots__ = ("body", "id", "received_at", "sender", "source_path", "subject")

    def __init__(
        self,
        *,
        id: str,
        source_path: str,
        sender: str,
        subject: str,
        received_at: str,
        body: str,
    ) -> None:
        self.id = id
        self.source_path = source_path
        self.sender = sender
        self.subject = subject
        self.received_at = received_at
        self.body = body

    def __repr__(self) -> str:
        return (
            f"EmailMessage(id={self.id!r}, sender={self.sender!r}, "
            f"subject={self.subject!r})"
        )

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, EmailMessage):
            return NotImplemented
        return all(
            getattr(self, name) == getattr(other, name)
            for name in ("id", "source_path", "sender", "subject", "received_at", "body")
        )

    def with_id(self, new_id: str) -> EmailMessage:
        return EmailMessage(
            id=new_id,
            source_path=self.source_path,
            sender=self.sender,
            subject=self.subject,
            received_at=self.received_at,
            body=self.body,
        )


def _email_id(path: Path) -> str:
    stem = _ID_RE.sub("-", path.stem.lower()).strip("-.")
    return stem or "email"


def _mtime_iso(path: Path) -> str:
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return ""
    return datetime.fromtimestamp(mtime, tz=UTC).astimezone().isoformat(timespec="seconds")


def _format_received(value: object, path: Path) -> str:
    if value:
        try:
            parsed = parsedate_to_datetime(str(value))
        except (TypeError, ValueError, IndexError):
            parsed = None
        if parsed is not None:
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=UTC)
            return parsed.isoformat(timespec="seconds")
    return _mtime_iso(path)


def _header_text(value: object) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split())


def html_to_text(markup: str) -> str:
    """Very small HTML-to-text conversion for HTML-only emails."""
    without_scripts = _SCRIPT_STYLE_RE.sub(" ", markup)
    with_breaks = _BREAK_RE.sub("\n", without_scripts)
    text = _TAG_RE.sub("", with_breaks)
    text = html.unescape(text)
    lines = [" ".join(line.split()) for line in text.splitlines()]
    return "\n".join(line for line in lines if line).strip()


def _extract_body(message: MIMEMessage) -> str:
    part = message.get_body(preferencelist=("plain", "html")) or message
    try:
        content = part.get_content()
    except (LookupError, UnicodeDecodeError):
        payload = part.get_payload(decode=True) or b""
        content = payload.decode("utf-8", "replace")
    if not isinstance(content, str):
        content = str(content)
    if part.get_content_type() == "text/html":
        content = html_to_text(content)
    return content.replace("\r\n", "\n").replace("\r", "\n").strip()


def _load_eml(path: Path) -> EmailMessage:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise EmailLoadError(f"cannot read {path}: {exc}") from exc
    try:
        parsed = BytesParser(policy=policy.default).parsebytes(raw)
    except Exception as exc:  # noqa: BLE001 - parser raises assorted errors
        raise EmailLoadError(f"cannot parse {path} as an .eml file: {exc}") from exc
    return EmailMessage(
        id=_email_id(path),
        source_path=str(path),
        sender=_header_text(parsed.get("From")),
        subject=_header_text(parsed.get("Subject")),
        received_at=_format_received(parsed.get("Date"), path),
        body=_extract_body(parsed),
    )


def _load_txt(path: Path) -> EmailMessage:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise EmailLoadError(f"cannot read {path}: {exc}") from exc
    body = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    return EmailMessage(
        id=_email_id(path),
        source_path=str(path),
        sender="",
        subject="",
        received_at=_mtime_iso(path),
        body=body,
    )


def load_email(path: Path) -> EmailMessage:
    """Load one .eml or .txt file. Other extensions are rejected."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".eml":
        return _load_eml(path)
    if suffix == ".txt":
        return _load_txt(path)
    raise EmailLoadError(f"unsupported file type '{suffix or path.name}' (expected .eml or .txt)")


def discover_files(input_path: Path) -> list[Path]:
    """Return the .eml/.txt files for a file or directory input, sorted by name."""
    input_path = Path(input_path)
    if input_path.is_file():
        if input_path.suffix.lower() not in SUPPORTED_SUFFIXES:
            raise EmailLoadError(
                f"unsupported input file '{input_path.name}' (expected .eml or .txt)"
            )
        return [input_path]
    if input_path.is_dir():
        return sorted(
            item
            for item in input_path.iterdir()
            if item.is_file()
            and item.suffix.lower() in SUPPORTED_SUFFIXES
            and not item.name.startswith(".")
        )
    raise FileNotFoundError(f"input path does not exist: {input_path}")


def load_emails(paths: list[Path]) -> list[EmailMessage]:
    """Load a batch of files, keeping ids unique even if file stems collide."""
    mails: list[EmailMessage] = []
    seen: dict[str, int] = {}
    for path in paths:
        mail = load_email(path)
        count = seen.get(mail.id, 0) + 1
        seen[mail.id] = count
        if count > 1:
            mail = mail.with_id(f"{mail.id}-{count}")
        mails.append(mail)
    return mails
