"""LLM client: request shape, validation, repair retry and error handling (no network)."""

from __future__ import annotations

import json
import urllib.error

import pytest
from conftest import TODAY, make_mail

from hr_mail_triage.llm import (
    DEFAULT_TIMEOUT_SECONDS,
    LLMConfig,
    LLMError,
    LLMResponseError,
    OpenAICompatibleClient,
    build_user_prompt,
    load_system_prompt,
    parse_json_payload,
)
from hr_mail_triage.models import SchemaError

SYSTEM_PROMPT = "Sei un assistente di triage. Rispondi solo con JSON."


def payload(**overrides):
    base = {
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
    base.update(overrides)
    return base


def completion(content: str) -> bytes:
    body = {
        "id": "chatcmpl-fake",
        "choices": [{"message": {"role": "assistant", "content": content}}],
    }
    return json.dumps(body).encode("utf-8")


class FakeSender:
    """Stands in for urllib.request.urlopen; records requests, replays canned replies."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []

    def __call__(self, request, timeout):
        self.requests.append(request)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def make_client(sender: FakeSender, *, api_key: str = "test-key") -> OpenAICompatibleClient:
    config = LLMConfig(
        base_url="https://llm.example.invalid/v1", model="fake-model", api_key=api_key
    )
    return OpenAICompatibleClient(config, SYSTEM_PROMPT, sender=sender)


MAIL = make_mail(
    "Vorrei 5 giorni di ferie dal 3 al 7 marzo 2026.\nGrazie,\nGiulia Bianchi", subject="Ferie"
)


def test_valid_json_is_accepted_in_one_call():
    sender = FakeSender(completion(json.dumps(payload())))
    result = make_client(sender).triage(MAIL, TODAY)
    assert result["category"] == "ferie"
    assert result["start_date"] == "2026-03-03"
    assert len(sender.requests) == 1


def test_malformed_json_then_valid_json_uses_one_repair_retry():
    sender = FakeSender(
        completion("Ecco il ticket: {non è JSON"), completion(json.dumps(payload()))
    )
    result = make_client(sender).triage(MAIL, TODAY)
    assert result["category"] == "ferie"
    assert len(sender.requests) == 2

    first_messages = json.loads(sender.requests[0].data)["messages"]
    second_messages = json.loads(sender.requests[1].data)["messages"]
    assert [m["role"] for m in first_messages] == ["system", "user"]
    assert first_messages[0]["content"] == SYSTEM_PROMPT
    assert [m["role"] for m in second_messages] == ["system", "user", "assistant", "user"]
    assert second_messages[2]["content"] == "Ecco il ticket: {non è JSON"
    assert "non è valida" in second_messages[3]["content"]
    assert "not valid JSON" in second_messages[3]["content"]


def test_schema_violation_also_triggers_repair():
    bad = payload(category="ferie estive", confidence="alta")
    sender = FakeSender(completion(json.dumps(bad)), completion(json.dumps(payload())))
    result = make_client(sender).triage(MAIL, TODAY)
    assert result["category"] == "ferie"
    assert len(sender.requests) == 2
    repair_user = json.loads(sender.requests[1].data)["messages"][-1]["content"]
    assert "category" in repair_user


def test_second_failure_gives_up_after_exactly_one_retry():
    sender = FakeSender(completion("still not json"), completion("nope, not json either"))
    with pytest.raises(LLMResponseError, match="after one repair retry"):
        make_client(sender).triage(MAIL, TODAY)
    assert len(sender.requests) == 2


def test_empty_first_reply_does_not_echo_an_assistant_message():
    sender = FakeSender(completion(""), completion(json.dumps(payload())))
    make_client(sender).triage(MAIL, TODAY)
    roles = [m["role"] for m in json.loads(sender.requests[1].data)["messages"]]
    assert roles == ["system", "user", "user"]


def test_markdown_fenced_json_is_accepted():
    fenced = "```json\n" + json.dumps(payload()) + "\n```"
    result = make_client(FakeSender(completion(fenced))).triage(MAIL, TODAY)
    assert result["priority"] == "normal"


def test_prose_around_json_is_accepted():
    chatty = "Ecco il risultato:\n" + json.dumps(payload()) + "\nSpero vada bene."
    result = make_client(FakeSender(completion(chatty))).triage(MAIL, TODAY)
    assert result["summary"] == "Richiesta ferie dal 3 al 7 marzo 2026."


def test_request_shape_and_auth_header():
    sender = FakeSender(completion(json.dumps(payload())))
    make_client(sender, api_key="test-key").triage(MAIL, TODAY)
    request = sender.requests[0]
    assert request.full_url == "https://llm.example.invalid/v1/chat/completions"
    assert request.get_method() == "POST"
    assert request.get_header("Authorization") == "Bearer test-key"
    body = json.loads(request.data)
    assert body["model"] == "fake-model"
    assert body["temperature"] == 0
    assert body["messages"][0]["role"] == "system"


def test_no_auth_header_without_api_key():
    sender = FakeSender(completion(json.dumps(payload())))
    make_client(sender, api_key="").triage(MAIL, TODAY)
    assert sender.requests[0].get_header("Authorization") is None


def test_http_error_becomes_llm_error_without_leaking_key():
    error = urllib.error.HTTPError(
        "https://llm.example.invalid/v1/chat/completions",
        500,
        "Server Error",
        hdrs=None,  # type: ignore[arg-type]
        fp=None,
    )
    error.read = lambda *args, **kwargs: b'{"error": "upstream down"}'  # type: ignore[method-assign]
    sender = FakeSender(error)
    with pytest.raises(LLMError, match="HTTP 500") as excinfo:
        make_client(sender, api_key="super-secret-key").triage(MAIL, TODAY)
    assert "super-secret-key" not in str(excinfo.value)


def test_network_error_becomes_llm_error():
    sender = FakeSender(urllib.error.URLError("connection refused"))
    with pytest.raises(LLMError, match="request to"):
        make_client(sender).triage(MAIL, TODAY)


def test_timeout_becomes_llm_error():
    sender = FakeSender(TimeoutError("timed out"))
    with pytest.raises(LLMError, match="timed out"):
        make_client(sender).triage(MAIL, TODAY)


@pytest.mark.parametrize(
    ("raw_body", "match"),
    [
        (b"<html>gateway error</html>", "non-JSON response body"),
        (b'{"choices": []}', "missing choices"),
        (b'{"choices": [{"message": {"content": 42}}]}', "not a string"),
        (b'{"unexpected": true}', "missing choices"),
    ],
)
def test_broken_response_bodies(raw_body, match):
    with pytest.raises(LLMError, match=match):
        make_client(FakeSender(raw_body)).triage(MAIL, TODAY)


def test_repair_retry_request_failure_propagates():
    sender = FakeSender(completion("bad json"), urllib.error.URLError("boom"))
    with pytest.raises(LLMError, match="boom"):
        make_client(sender).triage(MAIL, TODAY)


def test_client_requires_base_url_and_model():
    config = LLMConfig(base_url="", model="m")
    with pytest.raises(LLMError, match="required"):
        OpenAICompatibleClient(config, SYSTEM_PROMPT)


def test_config_from_env_prefers_hr_triage_names():
    env = {
        "HR_TRIAGE_LLM_BASE_URL": "https://llm.example.invalid/v1/",
        "HR_TRIAGE_LLM_MODEL": "hr-model",
        "HR_TRIAGE_LLM_API_KEY": "hr-key",
        "OPENAI_BASE_URL": "https://other.invalid/v1",
        "OPENAI_MODEL": "other-model",
        "OPENAI_API_KEY": "other-key",
    }
    config = LLMConfig.from_env(env)
    assert config == LLMConfig(
        base_url="https://llm.example.invalid/v1/",
        model="hr-model",
        api_key="hr-key",
        timeout=DEFAULT_TIMEOUT_SECONDS,
    )
    assert config is not None
    assert config.endpoint == "https://llm.example.invalid/v1/chat/completions"


def test_config_from_env_openai_fallback():
    env = {
        "OPENAI_BASE_URL": "https://api.openai.com/v1",
        "OPENAI_MODEL": "gpt-x",
        "OPENAI_API_KEY": "sk-fake",
        "HR_TRIAGE_LLM_TIMEOUT": "12.5",
    }
    config = LLMConfig.from_env(env)
    assert config is not None
    assert (config.model, config.api_key, config.timeout) == ("gpt-x", "sk-fake", 12.5)
    assert config.endpoint.endswith("/v1/chat/completions")


def test_config_from_env_incomplete_returns_none():
    assert LLMConfig.from_env({"OPENAI_BASE_URL": "https://x.invalid/v1"}) is None
    assert LLMConfig.from_env({"OPENAI_MODEL": "gpt-x"}) is None
    assert LLMConfig.from_env({}) is None


def test_config_timeout_env_invalid_value_falls_back():
    env = {
        "HR_TRIAGE_LLM_BASE_URL": "https://llm.example.invalid/v1",
        "HR_TRIAGE_LLM_MODEL": "m",
        "HR_TRIAGE_LLM_TIMEOUT": "soon",
    }
    config = LLMConfig.from_env(env)
    assert config is not None
    assert config.timeout == DEFAULT_TIMEOUT_SECONDS


def test_build_user_prompt_contains_reference_date_and_email():
    prompt = build_user_prompt(
        make_mail(
            "Vorrei ferie dal 3 al 7 marzo.",
            subject="Richiesta ferie",
            sender="Giulia Bianchi <giulia.bianchi@example.com>",
            msg_id="0001-ferie",
        ),
        TODAY,
    )
    assert "2026-02-16" in prompt
    assert "lunedì 16/02/2026" in prompt
    assert "Richiesta ferie" in prompt
    assert "Giulia Bianchi <giulia.bianchi@example.com>" in prompt
    assert "0001-ferie.eml" in prompt
    assert "Vorrei ferie dal 3 al 7 marzo." in prompt


def test_build_user_prompt_truncates_long_bodies():
    prompt = build_user_prompt(make_mail("x" * 20000), TODAY)
    assert "[... testo troncato ...]" in prompt
    assert len(prompt) < 20000


def test_load_system_prompt_reads_repo_file():
    prompt = load_system_prompt()
    assert "Formato di output" in prompt
    assert "needs_human_review" in prompt
    assert "ferie" in prompt and "rimborso" in prompt


def test_load_system_prompt_override(tmp_path, monkeypatch):
    override = tmp_path / "custom_prompt.md"
    override.write_text("PROMPT PERSONALIZZATO", encoding="utf-8")
    monkeypatch.setenv("HR_TRIAGE_PROMPT_PATH", str(override))
    assert load_system_prompt() == "PROMPT PERSONALIZZATO"
    assert load_system_prompt(override) == "PROMPT PERSONALIZZATO"


def test_parse_json_payload_rejects_empty():
    with pytest.raises(SchemaError, match="empty"):
        parse_json_payload("   ")
