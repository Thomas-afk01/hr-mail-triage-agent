"""Text helpers shared by the rule engine and the date parser."""

from __future__ import annotations

import re
import unicodedata

_WHITESPACE_RE = re.compile(r"\s+")
_TRANSLATION = str.maketrans(
    {
        "\u2019": "'",
        "\u2018": "'",
        "\u02bc": "'",
        "\u2013": "-",
        "\u2014": "-",
        "\u00a0": " ",
    }
)

_QUOTE_MARKERS_RE = re.compile(
    r"^(?:-{2,}\s*original message\s*-{2,}"
    r"|-{2,}\s*messaggio originale\s*-{2,}"
    r"|il giorno .{0,120} ha scritto:"
    r"|on .{0,120} wrote:"
    r"|_{5,})$",
    re.IGNORECASE,
)


def fold(text: str) -> str:
    """Lowercase, strip accents and normalise punctuation so keywords match reliably."""
    if not text:
        return ""
    normalised = unicodedata.normalize("NFD", text.translate(_TRANSLATION))
    stripped = "".join(ch for ch in normalised if unicodedata.category(ch) != "Mn")
    return _WHITESPACE_RE.sub(" ", stripped.lower()).strip()


def strip_quoted(text: str) -> str:
    """Drop quoted reply lines and everything after a reply marker."""
    if not text:
        return ""
    kept: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(">"):
            continue
        if _QUOTE_MARKERS_RE.match(stripped):
            break
        kept.append(line.rstrip())
    return "\n".join(kept).strip()


def collapse_whitespace(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", text or "").strip()
