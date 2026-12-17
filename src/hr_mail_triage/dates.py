"""Italian date extraction.

Supported forms (all resolved against a reference ``today`` date so the results are
deterministic and testable):

* ranges: "dal 3 al 7 marzo", "dal 3 marzo al 7 marzo 2026", "dal 29 aprile al 5 maggio",
  "3-7 marzo", "dal 3 marzo al 7", "dal 16/02/2026 al 18/02/2026"
* single dates: "15 marzo", "15 marzo 2026", "16/02/2026", "16/02", "16-02-2026",
  "16.02.2026", "2026-03-03"
* weekdays: "lunedì", "lunedì prossimo", "prossimo venerdì"
* relative words: "oggi" (only with a date-ish preposition), "domani", "dopodomani"
* "prossima settimana" -> Monday to Friday of the following week

Precedence: explicit ranges > explicit single dates > weekdays > relative words >
"prossima settimana". A year is inferred from ``today`` when missing; dates more
than 60 days in the past roll over to the next year.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from .textutil import fold

MONTHS: dict[str, int] = {
    "gennaio": 1,
    "febbraio": 2,
    "marzo": 3,
    "aprile": 4,
    "maggio": 5,
    "giugno": 6,
    "luglio": 7,
    "agosto": 8,
    "settembre": 9,
    "ottobre": 10,
    "novembre": 11,
    "dicembre": 12,
}

WEEKDAYS: dict[str, int] = {
    "lunedi": 0,
    "martedi": 1,
    "mercoledi": 2,
    "giovedi": 3,
    "venerdi": 4,
    "sabato": 5,
    "domenica": 6,
}

_YEAR_TOLERANCE_DAYS = 60
_MONTHS_ALT = "|".join(MONTHS)
_WEEKDAYS_ALT = "|".join(WEEKDAYS)

_RANGE_TWO_MONTHS_RE = re.compile(
    rf"\b(?:dal|da)\s+(?P<d1>\d{{1,2}})\s+(?P<m1>{_MONTHS_ALT})(?:\s+(?P<y1>\d{{4}}))?"
    rf"\s+(?:fino\s+al|fino\s+a|al|a)\s+(?P<d2>\d{{1,2}})\s+(?P<m2>{_MONTHS_ALT})"
    rf"(?:\s+(?P<y2>\d{{4}}))?\b"
)
_RANGE_SAME_MONTH_RE = re.compile(
    rf"\b(?:dal|da)\s+(?P<d1>\d{{1,2}})\s+(?:fino\s+al|fino\s+a|al|a)\s+(?P<d2>\d{{1,2}})"
    rf"\s+(?P<m1>{_MONTHS_ALT})(?:\s+(?P<y1>\d{{4}}))?\b"
)
_RANGE_DASH_RE = re.compile(
    rf"\b(?P<d1>\d{{1,2}})\s*-\s*(?P<d2>\d{{1,2}})\s+(?P<m1>{_MONTHS_ALT})"
    rf"(?:\s+(?P<y1>\d{{4}}))?\b"
)
_RANGE_NUMERIC_RE = re.compile(
    r"\b(?:dal|da)\s+(?P<d1>\d{1,2})/(?P<m1>\d{1,2})(?:/(?P<y1>\d{2,4}))?\s+"
    r"(?:fino\s+al|fino\s+a|al|a)\s+(?P<d2>\d{1,2})/(?P<m2>\d{1,2})(?:/(?P<y2>\d{2,4}))?\b"
)
_RANGE_OPEN_END_RE = re.compile(
    rf"\b(?:dal|da)\s+(?P<d1>\d{{1,2}})\s+(?P<m1>{_MONTHS_ALT})(?:\s+(?P<y1>\d{{4}}))?"
    rf"\s+(?:fino\s+al|fino\s+a|al|a)\s+(?P<d2>\d{{1,2}})\b"
)

_ISO_DATE_RE = re.compile(r"\b(?P<y>\d{4})-(?P<m>\d{2})-(?P<d>\d{2})\b")
_DAY_MONTH_RE = re.compile(
    rf"\b(?P<d>\d{{1,2}})\s+(?P<m>{_MONTHS_ALT})(?:\s+(?P<y>\d{{4}}))?\b"
)
_NUMERIC_FULL_RE = re.compile(r"(?<![\d/])(?P<d>\d{1,2})/(?P<m>\d{1,2})/(?P<y>\d{2,4})(?![\d/])")
_NUMERIC_SHORT_RE = re.compile(r"(?<![\d/])(?P<d>\d{1,2})/(?P<m>\d{1,2})(?![\d/])")
_DASH_FULL_RE = re.compile(r"\b(?P<d>\d{1,2})-(?P<m>\d{1,2})-(?P<y>\d{4})\b")
_DOT_FULL_RE = re.compile(r"\b(?P<d>\d{1,2})\.(?P<m>\d{1,2})\.(?P<y>\d{4})\b")

_WEEKDAY_RE = re.compile(
    rf"\b(?:(?P<pre>prossimo|prossima)\s+)?(?P<day>{_WEEKDAYS_ALT})"
    r"\b(?:\s+(?P<post>prossimo|prossima))?"
)
_RELATIVE_RE = re.compile(r"\b(?P<word>dopodomani|domani|oggi)\b")
_OGGI_CONTEXT_RE = re.compile(
    r"(?:^|\s)(?:dal|da|entro|per|il|a\s+partire\s+da|fino\s+a(?:l)?|gia\s+da)\s+$"
)
_WEEK_RE = re.compile(r"\b(?:la\s+)?(?:prossima\s+settimana|settimana\s+prossima)\b")


@dataclass(frozen=True)
class ExtractedDates:
    start: date | None = None
    end: date | None = None
    method: str | None = None

    @property
    def found(self) -> bool:
        return self.start is not None


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def expand_year(raw: str) -> int:
    value = int(raw)
    if len(raw) == 2:
        return 2000 + value if value < 70 else 1900 + value
    return value


def _resolve_year(day: int, month: int, today: date) -> date | None:
    for offset in range(5):
        candidate = _safe_date(today.year + offset, month, day)
        if candidate is None:
            continue
        if offset == 0 and candidate < today - timedelta(days=_YEAR_TOLERANCE_DAYS):
            continue
        return candidate
    return None


def _with_year(day: int, month: int, raw_year: str | None, today: date) -> date | None:
    if raw_year is None:
        return _resolve_year(day, month, today)
    return _safe_date(expand_year(raw_year), month, day)


def _month_range(
    day1: int,
    month1: int,
    year1: str | None,
    day2: int,
    month2: int,
    year2: str | None,
    today: date,
) -> tuple[date, date] | None:
    start: date | None = None
    end: date | None = None

    if year1 is not None and year2 is not None:
        start = _safe_date(expand_year(year1), month1, day1)
        end = _safe_date(expand_year(year2), month2, day2)
    elif year1 is not None:
        start = _safe_date(expand_year(year1), month1, day1)
        if start is not None:
            end_year = start.year if (month2, day2) >= (month1, day1) else start.year + 1
            end = _safe_date(end_year, month2, day2)
    elif year2 is not None:
        end = _safe_date(expand_year(year2), month2, day2)
        if end is not None:
            start_year = end.year if (month1, day1) <= (month2, day2) else end.year - 1
            start = _safe_date(start_year, month1, day1)
    else:
        start = _resolve_year(day1, month1, today)
        if start is not None:
            end_year = start.year if (month2, day2) >= (month1, day1) else start.year + 1
            end = _safe_date(end_year, month2, day2)

    if start is None or end is None or end < start:
        return None
    return start, end


def _open_end_range(day1: int, month: int, year1: str | None, day2: int, today: date):
    start = _with_year(day1, month, year1, today)
    if start is None:
        return None
    if day2 >= day1:
        end = _safe_date(start.year, month, day2)
    else:
        next_month = month + 1
        next_year = start.year
        if next_month == 13:
            next_month = 1
            next_year += 1
        end = _safe_date(next_year, next_month, day2)
    if end is None or end < start:
        return None
    return start, end


def _numeric_range(match: re.Match[str], today: date) -> tuple[date, date] | None:
    day1, month1 = int(match["d1"]), int(match["m1"])
    day2, month2 = int(match["d2"]), int(match["m2"])
    start = _with_year(day1, month1, match["y1"], today)
    if start is None:
        return None
    if match["y2"] is not None:
        end = _safe_date(expand_year(match["y2"]), month2, day2)
    else:
        end_year = start.year if (month2, day2) >= (month1, day1) else start.year + 1
        end = _safe_date(end_year, month2, day2)
    if end is None or end < start:
        return None
    return start, end


def _match_ranges(text: str, today: date) -> tuple[date, date] | None:
    for match in _RANGE_TWO_MONTHS_RE.finditer(text):
        result = _month_range(
            int(match["d1"]),
            MONTHS[match["m1"]],
            match["y1"],
            int(match["d2"]),
            MONTHS[match["m2"]],
            match["y2"],
            today,
        )
        if result is not None:
            return result
    for match in _RANGE_SAME_MONTH_RE.finditer(text):
        month = MONTHS[match["m1"]]
        result = _month_range(
            int(match["d1"]), month, match["y1"], int(match["d2"]), month, match["y1"], today
        )
        if result is not None:
            return result
    for match in _RANGE_DASH_RE.finditer(text):
        month = MONTHS[match["m1"]]
        result = _month_range(
            int(match["d1"]), month, match["y1"], int(match["d2"]), month, match["y1"], today
        )
        if result is not None:
            return result
    for match in _RANGE_NUMERIC_RE.finditer(text):
        result = _numeric_range(match, today)
        if result is not None:
            return result
    for match in _RANGE_OPEN_END_RE.finditer(text):
        result = _open_end_range(
            int(match["d1"]), MONTHS[match["m1"]], match["y1"], int(match["d2"]), today
        )
        if result is not None:
            return result
    return None


def _collect_singles(text: str, today: date) -> list[date]:
    found: list[date] = []
    for match in _ISO_DATE_RE.finditer(text):
        value = _safe_date(int(match["y"]), int(match["m"]), int(match["d"]))
        if value is not None:
            found.append(value)
    for match in _DAY_MONTH_RE.finditer(text):
        value = _with_year(int(match["d"]), MONTHS[match["m"]], match["y"], today)
        if value is not None:
            found.append(value)
    for pattern in (_NUMERIC_FULL_RE, _DASH_FULL_RE, _DOT_FULL_RE):
        for match in pattern.finditer(text):
            value = _safe_date(expand_year(match["y"]), int(match["m"]), int(match["d"]))
            if value is not None:
                found.append(value)
    for match in _NUMERIC_SHORT_RE.finditer(text):
        value = _with_year(int(match["d"]), int(match["m"]), None, today)
        if value is not None:
            found.append(value)
    return found


def _match_weekday(text: str, today: date) -> date | None:
    match = _WEEKDAY_RE.search(text)
    if match is None:
        return None
    target = WEEKDAYS[match["day"]]
    delta = (target - today.weekday()) % 7
    if (match["pre"] or match["post"]) and delta == 0:
        delta = 7
    return today + timedelta(days=delta)


def _match_relatives(text: str, today: date) -> list[date]:
    found: list[date] = []
    for match in _RELATIVE_RE.finditer(text):
        word = match["word"]
        if word == "oggi":
            before = text[max(0, match.start() - 30) : match.start()]
            if not _OGGI_CONTEXT_RE.search(before):
                continue
            found.append(today)
        elif word == "domani":
            found.append(today + timedelta(days=1))
        else:
            found.append(today + timedelta(days=2))
    return found


def _match_next_week(text: str, today: date) -> tuple[date, date] | None:
    if not _WEEK_RE.search(text):
        return None
    next_monday = today + timedelta(days=7 - today.weekday())
    return next_monday, next_monday + timedelta(days=4)


def extract_dates(text: str, today: date) -> ExtractedDates:
    """Extract the most relevant date or period from an Italian email text."""
    if not text or not text.strip():
        return ExtractedDates()
    folded = fold(text)

    period = _match_ranges(folded, today)
    if period is not None:
        return ExtractedDates(start=period[0], end=period[1], method="range")

    singles = _collect_singles(folded, today)
    if singles:
        return ExtractedDates(start=min(singles), end=max(singles), method="single")

    weekday = _match_weekday(folded, today)
    if weekday is not None:
        return ExtractedDates(start=weekday, end=weekday, method="weekday")

    relatives = _match_relatives(folded, today)
    if relatives:
        return ExtractedDates(start=min(relatives), end=max(relatives), method="relative")

    week = _match_next_week(folded, today)
    if week is not None:
        return ExtractedDates(start=week[0], end=week[1], method="week")

    return ExtractedDates()
