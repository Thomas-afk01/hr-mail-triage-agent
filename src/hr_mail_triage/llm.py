"""Optional LLM engine: OpenAI-compatible /v1/chat/completions with strict JSON validation.

Flow per email:

1. Send system prompt (prompts/triage_system.md) + email as the user message.
2. Parse the reply as JSON and validate it strictly against the ticket schema.
3. On malformed/invalid output, send ONE repair request containing the error and the
   previous answer. If that also fails, raise ``LLMResponseError`` so the caller can
   fall back to the rule engine.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from .mail import EmailMessage
from .models import LLM_FIELDS, SchemaError, Ticket, validate_llm_payload

PROMPT_ENV_VAR = "HR_TRIAGE_PROMPT_PATH"
DEFAULT_TIMEOUT_SECONDS = 30.0
MAX_BODY_CHARS = 6000
REPO_PROMPT_PATH = Path(__file__).resolve().parents[2] / "prompts" / "triage_system.md"
_WEEKDAYS_IT = ("lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica")
_FENCE_RE = re.compile(r"^```[a-zA-Z0-9_-]*\s*|\s*```$")


class LLMError(RuntimeError):
    """Base class for every failure in the LLM path."""


class LLMConfigError(LLMError):
    """Raised when the LLM endpoint configuration is incomplete."""


class LLMResponseError(LLMError):
    """Raised when model output is unusable even after the repair retry."""


@dataclass(frozen=True)
class LLMConfig:
    base_url: str
    model: str
    api_key: str = ""
    timeout: float = DEFAULT_TIMEOUT_SECONDS

    @property
    def endpoint(self) -> str:
        return self.base_url.rstrip("/") + "/chat/completions"

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> LLMConfig | None:
        """Read configuration from the environment.

        Primary names: HR_TRIAGE_LLM_BASE_URL, HR_TRIAGE_LLM_MODEL,
        HR_TRIAGE_LLM_API_KEY, HR_TRIAGE_LLM_TIMEOUT.
        OPENAI_BASE_URL, OPENAI_MODEL and OPENAI_API_KEY are accepted as fallbacks.
        Returns None when base URL or model is missing.
        """
        source: Mapping[str, str] = os.environ if env is None else env
        base_url = (source.get("HR_TRIAGE_LLM_BASE_URL") or source.get("OPENAI_BASE_URL") or "")
        model = (source.get("HR_TRIAGE_LLM_MODEL") or source.get("OPENAI_MODEL") or "")
        api_key = (source.get("HR_TRIAGE_LLM_API_KEY") or source.get("OPENAI_API_KEY") or "")
        base_url, model, api_key = base_url.strip(), model.strip(), api_key.strip()
        if not base_url or not model:
            return None
        timeout = DEFAULT_TIMEOUT_SECONDS
        raw_timeout = source.get("HR_TRIAGE_LLM_TIMEOUT")
        if raw_timeout:
            try:
                timeout = float(raw_timeout)
            except ValueError:
                timeout = DEFAULT_TIMEOUT_SECONDS
        return cls(base_url=base_url, model=model, api_key=api_key, timeout=timeout)


def _packaged_prompt() -> str | None:
    try:
        from importlib import resources

        target = resources.files("hr_mail_triage").joinpath("prompts/triage_system.md")
        if target.is_file():
            return target.read_text(encoding="utf-8").strip()
    except (FileNotFoundError, ModuleNotFoundError, OSError, AttributeError):
        return None
    return None


def load_system_prompt(path: str | os.PathLike[str] | None = None) -> str:
    """Load prompts/triage_system.md from the repo, an override path, or the wheel."""
    candidates: list[Path] = []
    if path is not None:
        candidates.append(Path(path))
    env_value = os.environ.get(PROMPT_ENV_VAR)
    if env_value:
        candidates.append(Path(env_value))
    candidates.append(REPO_PROMPT_PATH)
    for candidate in candidates:
        if candidate.is_file():
            return candidate.read_text(encoding="utf-8").strip()
    packaged = _packaged_prompt()
    if packaged is not None:
        return packaged
    raise FileNotFoundError(f"system prompt not found (looked for {REPO_PROMPT_PATH})")


def build_user_prompt(mail: EmailMessage, today: date) -> str:
    """Render the email as the user message, with the reference date for relative dates."""
    body = mail.body.strip()
    if len(body) > MAX_BODY_CHARS:
        body = body[:MAX_BODY_CHARS].rstrip() + "\n[... testo troncato ...]"
    weekday = _WEEKDAYS_IT[today.weekday()]
    return (
        f"Oggi è {weekday} {today.strftime('%d/%m/%Y')} "
        f"(data di riferimento: {today.isoformat()}).\n"
        "Risolvi le date relative (oggi, domani, giorni della settimana, prossima settimana) "
        "rispetto a questa data.\n\n"
        "=== EMAIL DA CLASSIFICARE ===\n"
        f"File: {Path(mail.source_path).name}\n"
        f"Da: {mail.sender or '(sconosciuto)'}\n"
        f"Oggetto: {mail.subject or '(nessun oggetto)'}\n"
        f"Data ricezione: {mail.received_at or '(sconosciuta)'}\n"
        "\n"
        f"{body}\n"
        "=== FINE EMAIL ===\n"
    )


def parse_json_payload(raw: str) -> Any:
    """Parse model output as JSON, tolerating markdown fences and small chatter around it."""
    if not isinstance(raw, str) or not raw.strip():
        raise SchemaError("response is empty")
    text = _FENCE_RE.sub("", raw.strip()).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError as first_error:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            try:
                return json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                pass
        raise SchemaError(f"response is not valid JSON: {first_error.msg}") from first_error


Sender = Callable[[urllib.request.Request, float], bytes]


def _urlopen_sender(request: urllib.request.Request, timeout: float) -> bytes:
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
        return response.read()


def _http_error_detail(exc: urllib.error.HTTPError) -> str:
    try:
        raw = exc.read(300)
    except (OSError, ValueError):
        return ""
    if not raw:
        return ""
    text = " ".join(raw.decode("utf-8", "replace").split())
    return f": {text[:200]}" if text else ""


class OpenAICompatibleClient:
    """Minimal stdlib client for an OpenAI-compatible /v1/chat/completions endpoint."""

    def __init__(self, config: LLMConfig, system_prompt: str, sender: Sender | None = None):
        if not config.base_url or not config.model:
            raise LLMConfigError("LLM base URL and model are required")
        self.config = config
        self.system_prompt = system_prompt
        self._sender: Sender = sender or _urlopen_sender

    def triage(self, mail: EmailMessage, today: date) -> dict[str, Any]:
        """Return a validated ticket payload, with one repair retry on invalid output."""
        messages = self._initial_messages(mail, today)
        raw = self._chat(messages)
        try:
            return validate_llm_payload(parse_json_payload(raw))
        except SchemaError as exc:
            repair = self._repair_messages(messages, raw, exc)
            repaired_raw = self._chat(repair)
            try:
                return validate_llm_payload(parse_json_payload(repaired_raw))
            except SchemaError as second:
                raise LLMResponseError(
                    f"invalid model output after one repair retry: {second}"
                ) from second

    def _initial_messages(self, mail: EmailMessage, today: date) -> list[dict[str, str]]:
        return [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": build_user_prompt(mail, today)},
        ]

    def _repair_messages(
        self, messages: list[dict[str, str]], raw: str, error: SchemaError
    ) -> list[dict[str, str]]:
        repair_prompt = (
            f"La risposta precedente non è valida: {error}.\n"
            "Restituisci SOLO l'oggetto JSON corretto, senza markdown e senza testo aggiuntivo, "
            "con esattamente queste chiavi: " + ", ".join(sorted(LLM_FIELDS)) + "."
        )
        repaired = list(messages)
        if raw.strip():
            repaired.append({"role": "assistant", "content": raw[:4000]})
        repaired.append({"role": "user", "content": repair_prompt})
        return repaired

    def _chat(self, messages: list[dict[str, str]]) -> str:
        payload = {"model": self.config.model, "messages": messages, "temperature": 0}
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        request = urllib.request.Request(
            self.config.endpoint, data=data, headers=headers, method="POST"
        )
        try:
            raw = self._sender(request, self.config.timeout)
        except urllib.error.HTTPError as exc:
            detail = _http_error_detail(exc)
            raise LLMError(f"HTTP {exc.code} from {self.config.endpoint}{detail}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise LLMError(f"request to {self.config.endpoint} failed: {exc}") from exc
        try:
            body = json.loads(raw.decode("utf-8", "replace"))
        except json.JSONDecodeError as exc:
            raise LLMError("LLM endpoint returned a non-JSON response body") from exc
        try:
            content = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError("LLM response is missing choices[0].message.content") from exc
        if not isinstance(content, str):
            raise LLMError("LLM message content is not a string")
        return content


def ticket_from_llm(mail: EmailMessage, payload: dict[str, Any]) -> Ticket:
    """Combine email metadata with a validated LLM payload."""
    return Ticket(
        id=mail.id,
        received_at=mail.received_at,
        employee_name=payload["employee_name"],
        category=payload["category"],
        priority=payload["priority"],
        start_date=payload["start_date"],
        end_date=payload["end_date"],
        summary=payload["summary"],
        needs_human_review=payload["needs_human_review"],
        review_rationale=payload["review_rationale"],
        engine="llm",
        confidence=payload["confidence"],
        fallback_reason=None,
    )
