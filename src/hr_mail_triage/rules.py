"""Deterministic, offline rule engine for Italian HR/payroll emails."""

from __future__ import annotations

import re
from datetime import date, timedelta

from .dates import ExtractedDates, extract_dates
from .mail import EmailMessage
from .models import Ticket
from .textutil import fold, strip_quoted

# Weighted Italian keywords per category. Weights are evidence strength, not probabilities:
# a primary keyword (3.0) alone is enough to win a category; secondary cues add to it.
CATEGORY_KEYWORDS: dict[str, dict[str, float]] = {
    "ferie": {
        "ferie": 3.0,
        "giorno di ferie": 2.0,
        "giorni di ferie": 2.0,
        "settimana di ferie": 2.0,
        "vacanza": 1.5,
        "vacanze": 1.5,
        "congedo": 1.0,
    },
    "malattia": {
        "malattia": 3.0,
        "certificato medico": 2.0,
        "certificato di malattia": 2.0,
        "assenza per malattia": 2.0,
        "infortunio": 2.0,
        "incidente sul lavoro": 2.0,
        "influenza": 1.5,
        "febbre": 1.0,
    },
    "permesso": {
        "permesso": 3.0,
        "permessi": 3.0,
        "permesso retribuito": 2.0,
        "legge 104": 2.0,
        "l. 104": 2.0,
        "l.104": 2.0,
        "104/92": 2.0,
        "visita medica": 2.0,
        "ore di permesso": 1.5,
        "permesso personale": 1.5,
    },
    "cedolino": {
        "cedolino": 3.0,
        "cedolini": 3.0,
        "busta paga": 2.0,
        "buste paga": 2.0,
        "prospetto paga": 2.0,
        "prospetto di paga": 2.0,
        "stipendio": 2.0,
        "stipendi": 2.0,
        "retribuzione": 1.0,
        "conguaglio": 1.0,
        "modello 730": 1.5,
        "certificazione unica": 1.5,
        "trattenute": 1.0,
        "trattenuta": 1.0,
    },
    "contratto": {
        "contratto": 3.0,
        "contratti": 3.0,
        "rinnovo": 2.0,
        "assunzione": 2.0,
        "lettera di assunzione": 2.0,
        "tempo indeterminato": 2.0,
        "tempo determinato": 2.0,
        "apprendistato": 2.0,
        "dimissioni": 2.0,
        "preavviso": 1.5,
        "trasformazione": 1.5,
        "tirocinio": 1.0,
    },
    "rimborso": {
        "rimborso": 3.0,
        "rimborsi": 3.0,
        "rimborso spese": 2.0,
        "nota spese": 2.0,
        "note spese": 2.0,
        "trasferta": 2.0,
        "trasferte": 2.0,
        "spese di viaggio": 1.5,
        "rimborso chilometrico": 1.5,
        "spese": 1.0,
        "indennita": 1.0,
    },
}

# Order is the tie-breaker when two categories score exactly the same.
CATEGORY_ORDER: tuple[str, ...] = (
    "ferie",
    "malattia",
    "permesso",
    "cedolino",
    "contratto",
    "rimborso",
)

# Categories where a missing date is a gap a human should close.
DATE_REQUIRED_CATEGORIES: frozenset[str] = frozenset({"ferie", "malattia", "permesso"})

LOW_PRIORITY_PHRASES: tuple[str, ...] = (
    "non urgente",
    "non e urgente",
    "senza urgenza",
    "nessuna fretta",
    "senza fretta",
    "non c e fretta",
    "non c'e fretta",
    "con calma",
    "quando possibile",
    "quando avete tempo",
    "quando avete un momento",
    "per vostra conoscenza",
    "a titolo informativo",
    "informativo",
)
URGENT_PHRASES: tuple[str, ...] = (
    "urgente",
    "urgentissimo",
    "urgenza",
    "urgenze",
    "improrogabile",
    "entro oggi",
    "scadenza oggi",
    "sollecito urgente",
)
HIGH_PRIORITY_PHRASES: tuple[str, ...] = (
    "sollecito",
    "sollecitare",
    "al piu presto",
    "prioritario",
    "importante",
    "scadenza",
    "scade",
    "scaduto",
    "scaduta",
    "entro domani",
    "entro 24 ore",
    "entro 48 ore",
    "in ritardo",
)

SUPPORTED_CATEGORIES: tuple[str, ...] = CATEGORY_ORDER + ("altro",)

REVIEW_CONFIDENCE_THRESHOLD = 0.60
MAX_CONFIDENCE = 0.90

_ITALIAN_MONTH_NAMES: tuple[str, ...] = (
    "gennaio",
    "febbraio",
    "marzo",
    "aprile",
    "maggio",
    "giugno",
    "luglio",
    "agosto",
    "settembre",
    "ottobre",
    "novembre",
    "dicembre",
)

_SUMMARY_LABELS: dict[str, str] = {
    "ferie": "Richiesta ferie",
    "malattia": "Comunicazione di malattia",
    "permesso": "Richiesta permesso",
    "cedolino": "Richiesta relativa a cedolino/stipendio",
    "contratto": "Richiesta relativa al contratto di lavoro",
    "rimborso": "Richiesta di rimborso spese",
}

_NAME_TOKEN_PATTERN = re.compile(r"[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ]+(?:['’][A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ]+)?")
_NAME_TOKEN_TEXT = r"[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ]+(?:['’][A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ]+)?"
_FULL_NAME_RE = re.compile(rf"^{_NAME_TOKEN_TEXT}(?:\s+{_NAME_TOKEN_TEXT}){{1,2}}$")
_SELF_INTRO_RE = re.compile(r"\b(?:sono|mi chiamo|mi presento:?)\s+([^\n,;.(]{2,50})")

_NON_NAMES: frozenset[str] = frozenset(
    {
        "cordiali saluti",
        "distinti saluti",
        "un saluto",
        "buongiorno",
        "buonasera",
        "risorse umane",
        "ufficio personale",
        "ufficio del personale",
        "amministrazione",
        "reparto amministrazione",
        "human resources",
        "posta interna",
        "servizio clienti",
    }
)
_NON_NAME_TOKENS: frozenset[str] = frozenset(
    {
        "saluti",
        "grazie",
        "personale",
        "risorse",
        "umane",
        "ufficio",
        "reparto",
        "amministrazione",
        "azienda",
        "servizio",
        "supporto",
        "clienti",
        "cordiali",
        "distinti",
    }
)

_GREETING_RE = re.compile(
    r"^(?:buongiorno|buonasera|buon\s+pomeriggio|salve|gentile|gentili|spettabile|"
    r"egregio|egregia|ciao)\b.*$",
    re.IGNORECASE,
)


def _phrase_pattern(phrase: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])")


_CATEGORY_PATTERNS: dict[str, list[tuple[str, float, re.Pattern[str]]]] = {
    category: [
        (keyword, weight, _phrase_pattern(keyword)) for keyword, weight in keywords.items()
    ]
    for category, keywords in CATEGORY_KEYWORDS.items()
}
_LOW_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (phrase, _phrase_pattern(phrase)) for phrase in LOW_PRIORITY_PHRASES
]
_URGENT_PATTERNS: list[re.Pattern[str]] = [_phrase_pattern(p) for p in URGENT_PHRASES]
_HIGH_PATTERNS: list[re.Pattern[str]] = [_phrase_pattern(p) for p in HIGH_PRIORITY_PHRASES]


def classify_category(folded_text: str) -> tuple[str, float, list[str]]:
    """Return (category, keyword score, matched keywords). Falls back to ``altro``."""
    best_category = "altro"
    best_score = 0.0
    best_hits: list[str] = []
    for category in CATEGORY_ORDER:
        hits: list[str] = []
        score = 0.0
        for keyword, weight, pattern in _CATEGORY_PATTERNS[category]:
            if pattern.search(folded_text):
                hits.append(keyword)
                score += weight
        if score > best_score:
            best_category, best_score, best_hits = category, score, hits
    return best_category, best_score, best_hits


def detect_priority(
    folded_text: str, category: str, start: date | None, today: date
) -> tuple[str, bool]:
    """Return (priority, explicit_keyword_used).

    Explicit "non urgente"/"senza fretta" style phrases are masked before scanning for
    urgency keywords. Without an explicit signal, an absence starting within two days
    (one day for malattia) is raised to ``high``.
    """
    masked = folded_text
    low_found = False
    for _phrase, pattern in _LOW_PATTERNS:
        if pattern.search(masked):
            low_found = True
            masked = pattern.sub(" ", masked)
    if any(pattern.search(masked) for pattern in _URGENT_PATTERNS):
        return "urgent", True
    if any(pattern.search(masked) for pattern in _HIGH_PATTERNS):
        return "high", True
    if low_found:
        return "low", True
    if start is not None and category in DATE_REQUIRED_CATEGORIES:
        # Absences starting now or within the next days need a quick look; past or
        # distant dates, and reference dates on other categories, do not.
        horizon = today + timedelta(days=1 if category == "malattia" else 2)
        if today - timedelta(days=7) <= start <= horizon:
            return "high", False
    return "normal", False


def _clean_candidate(value: str) -> str | None:
    candidate = " ".join(value.replace(",", " ").split())
    if not _FULL_NAME_RE.match(candidate):
        return None
    lowered = candidate.lower()
    if lowered in _NON_NAMES:
        return None
    if any(token.lower() in _NON_NAME_TOKENS for token in candidate.split()):
        return None
    return candidate


def _strip_punctuation(line: str) -> str:
    return line.strip().strip(".,;:!?-\u2013\u2014\"'()[]")


def _display_name(sender: str) -> str | None:
    if not sender:
        return None
    raw = sender.split("<", 1)[0] if "<" in sender else sender
    raw = raw.strip().strip('"').strip("'")
    return _clean_candidate(raw)


def _candidate_from_capture(capture: str) -> str | None:
    tokens: list[str] = []
    for token in capture.split():
        if _NAME_TOKEN_PATTERN.fullmatch(token):
            tokens.append(token)
            if len(tokens) == 3:
                break
        else:
            break
    if len(tokens) < 2:
        return None
    return _clean_candidate(" ".join(tokens))


def _name_from_signature(body: str) -> str | None:
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    for line in reversed(lines[-5:]):
        candidate = _clean_candidate(_strip_punctuation(line))
        if candidate:
            return candidate
    return None


def extract_employee_name(sender: str, body: str) -> str | None:
    """Find the employee's full name from the From header, self-intro or signature."""
    display = _display_name(sender)
    if display:
        return display
    for match in _SELF_INTRO_RE.finditer(body):
        candidate = _candidate_from_capture(match.group(1))
        if candidate:
            return candidate
    return _name_from_signature(body)


def compute_confidence(
    category: str,
    keyword_score: float,
    *,
    has_dates: bool,
    has_employee: bool,
    explicit_priority: bool,
) -> float:
    """Heuristic confidence in [0.20, 0.90]; never claims certainty."""
    confidence = 0.20
    if category != "altro":
        confidence += min(0.40, 0.14 * keyword_score)
    if has_dates:
        confidence += 0.15
    if has_employee:
        confidence += 0.10
    if explicit_priority:
        confidence += 0.05
    return round(min(MAX_CONFIDENCE, confidence), 2)


def review_reasons(
    category: str, confidence: float, dates: ExtractedDates, employee: str | None
) -> list[str]:
    reasons: list[str] = []
    if category == "altro":
        reasons.append("categoria non riconosciuta")
    if confidence < REVIEW_CONFIDENCE_THRESHOLD:
        reasons.append(f"confidenza bassa ({confidence:.2f})")
    if category in DATE_REQUIRED_CATEGORIES and dates.start is None:
        reasons.append("date non trovate")
    if employee is None:
        reasons.append("dipendente non identificato")
    return reasons


def build_rationale(
    category: str,
    confidence: float,
    dates: ExtractedDates,
    employee: str | None,
    explicit_priority: bool,
    reasons: list[str],
) -> str:
    if reasons:
        return "Revisione umana consigliata: " + "; ".join(reasons) + "."
    parts = [f"categoria '{category}' con confidenza {confidence:.2f}"]
    if dates.start is not None:
        parts.append("date estratte")
    if employee:
        parts.append("dipendente identificato")
    if explicit_priority:
        parts.append("priorità esplicita nel testo")
    return "Nessuna revisione necessaria: " + ", ".join(parts) + "."


def format_italian_date(value: date) -> str:
    return f"{value.day} {_ITALIAN_MONTH_NAMES[value.month - 1]} {value.year}"


def _date_phrase(dates: ExtractedDates) -> str:
    if dates.start is None:
        return ""
    if dates.end is not None and dates.end != dates.start:
        return (
            f" dal {format_italian_date(dates.start)} al {format_italian_date(dates.end)}"
        )
    return f" per il {format_italian_date(dates.start)}"


def _snippet(body: str, limit: int = 84) -> str:
    for line in strip_quoted(body).splitlines():
        text = " ".join(line.split())
        if not text or _GREETING_RE.match(text):
            continue
        if len(text) > limit:
            cut = text[: limit - 1].rstrip()
            if " " in cut:
                cut = cut.rsplit(" ", 1)[0]
            return cut + "…"
        return text
    return ""


def build_summary(category: str, dates: ExtractedDates, body: str) -> str:
    """Short Italian one-liner built from templates (deterministic)."""
    if category == "altro":
        snippet = _snippet(body)
        if snippet:
            return f"Messaggio da classificare: «{snippet}»"[:200]
        return "Messaggio da classificare: contenuto non riconosciuto."
    label = _SUMMARY_LABELS[category]
    return (label + _date_phrase(dates)).strip() + "."


def triage_rules(mail: EmailMessage, today: date) -> Ticket:
    """Triage one email with the deterministic rule engine."""
    body = strip_quoted(mail.body)
    composed = f"{mail.subject}\n{body}"
    folded = fold(composed)

    category, keyword_score, _hits = classify_category(folded)
    dates = extract_dates(composed, today)
    employee = extract_employee_name(mail.sender, body)
    priority, explicit_priority = detect_priority(folded, category, dates.start, today)
    confidence = compute_confidence(
        category,
        keyword_score,
        has_dates=dates.start is not None,
        has_employee=employee is not None,
        explicit_priority=explicit_priority,
    )
    reasons = review_reasons(category, confidence, dates, employee)
    rationale = build_rationale(
        category, confidence, dates, employee, explicit_priority, reasons
    )
    summary = build_summary(category, dates, body)

    return Ticket(
        id=mail.id,
        received_at=mail.received_at,
        employee_name=employee,
        category=category,
        priority=priority,
        start_date=dates.start.isoformat() if dates.start else None,
        end_date=dates.end.isoformat() if dates.end else None,
        summary=summary,
        needs_human_review=bool(reasons),
        review_rationale=rationale,
        engine="rules",
        confidence=confidence,
        fallback_reason=None,
    )
