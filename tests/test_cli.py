"""CLI behaviour: flags, exit codes, output files, LLM mode and fallback."""

from __future__ import annotations

import json

import pytest
from conftest import INBOX

from hr_mail_triage import cli
from hr_mail_triage.llm import LLMError

LLM_ENV_VARS = (
    "HR_TRIAGE_LLM_BASE_URL",
    "HR_TRIAGE_LLM_MODEL",
    "HR_TRIAGE_LLM_API_KEY",
    "HR_TRIAGE_LLM_TIMEOUT",
    "HR_TRIAGE_PROMPT_PATH",
    "OPENAI_BASE_URL",
    "OPENAI_MODEL",
    "OPENAI_API_KEY",
)

FAKE_PAYLOAD = {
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


@pytest.fixture(autouse=True)
def clean_llm_env(monkeypatch):
    for name in LLM_ENV_VARS:
        monkeypatch.delenv(name, raising=False)


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_offline_run_writes_outputs_and_prints_summary(tmp_path, capsys):
    out = tmp_path / "out"
    code = cli.main([str(INBOX), "--offline", "--today", "2026-02-16", "--output", str(out)])
    captured = capsys.readouterr()
    assert code == 0
    assert captured.err == ""
    for name in ("tickets.csv", "tickets.jsonl", "summary.md"):
        assert (out / name).is_file(), name

    stdout = captured.out
    assert "id" in stdout.splitlines()[0]
    assert "0001-ferie-marzo" in stdout
    assert "10 emails | 1 need review | engine: rules (offline) | today: 2026-02-16" in stdout
    assert (
        "by category: ferie=2, malattia=1, permesso=2, cedolino=2, "
        "contratto=1, rimborso=1, altro=1" in stdout
    )
    assert "by priority: low=3, normal=4, high=2, urgent=1" in stdout
    assert f"wrote: {out / 'tickets.csv'}, {out / 'tickets.jsonl'}, {out / 'summary.md'}" in stdout

    rows = read_jsonl(out / "tickets.jsonl")
    assert len(rows) == 10
    assert {row["engine"] for row in rows} == {"rules"}
    assert {row["fallback_reason"] for row in rows} == {None}


def test_default_mode_is_offline(tmp_path, capsys):
    code = cli.main([str(INBOX), "--today", "2026-02-16", "--output", str(tmp_path)])
    assert code == 0
    capsys.readouterr()
    rows = read_jsonl(tmp_path / "tickets.jsonl")
    assert {row["engine"] for row in rows} == {"rules"}


def test_single_file_input(tmp_path, capsys):
    source = INBOX / "0008-sollecito-stipendio.eml"
    code = cli.main([str(source), "--today", "2026-02-16", "--output", str(tmp_path)])
    assert code == 0
    out = capsys.readouterr().out
    assert "1 emails | 0 need review" in out
    rows = read_jsonl(tmp_path / "tickets.jsonl")
    assert len(rows) == 1
    assert rows[0]["id"] == "0008-sollecito-stipendio"
    assert rows[0]["priority"] == "urgent"


def test_missing_input_file(tmp_path, capsys):
    code = cli.main([str(tmp_path / "nope.eml"), "--output", str(tmp_path / "out")])
    captured = capsys.readouterr()
    assert code == 2
    assert "error:" in captured.err
    assert "does not exist" in captured.err


def test_empty_directory(tmp_path, capsys):
    empty = tmp_path / "empty"
    empty.mkdir()
    code = cli.main([str(empty), "--output", str(tmp_path / "out")])
    captured = capsys.readouterr()
    assert code == 2
    assert "no .eml or .txt files found" in captured.err


def test_unsupported_single_file(tmp_path, capsys):
    notes = tmp_path / "notes.md"
    notes.write_text("x", encoding="utf-8")
    code = cli.main([str(notes), "--output", str(tmp_path / "out")])
    captured = capsys.readouterr()
    assert code == 2
    assert "unsupported input file" in captured.err


def test_invalid_today_is_a_usage_error(tmp_path, capsys):
    with pytest.raises(SystemExit) as excinfo:
        cli.main([str(INBOX), "--today", "16-02-2026", "--output", str(tmp_path)])
    assert excinfo.value.code == 2
    assert "YYYY-MM-DD" in capsys.readouterr().err


def test_offline_and_llm_are_mutually_exclusive(tmp_path, capsys):
    with pytest.raises(SystemExit) as excinfo:
        cli.main([str(INBOX), "--offline", "--llm", "--output", str(tmp_path)])
    assert excinfo.value.code == 2
    assert "not allowed with argument" in capsys.readouterr().err


def test_llm_without_configuration_exits_with_hint(tmp_path, capsys):
    code = cli.main([str(INBOX), "--llm", "--today", "2026-02-16", "--output", str(tmp_path)])
    captured = capsys.readouterr()
    assert code == 2
    assert "HR_TRIAGE_LLM_BASE_URL" in captured.err
    assert "HR_TRIAGE_LLM_MODEL" in captured.err
    assert not (tmp_path / "tickets.csv").exists()


def test_llm_mode_uses_client(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("HR_TRIAGE_LLM_BASE_URL", "https://llm.example.invalid/v1")
    monkeypatch.setenv("HR_TRIAGE_LLM_MODEL", "fake-model")
    monkeypatch.setenv("HR_TRIAGE_LLM_API_KEY", "fake-key")
    seen = {}

    class FakeClient:
        def __init__(self, config, system_prompt):
            seen["config"] = config
            seen["prompt"] = system_prompt

        def triage(self, mail, today):
            return dict(FAKE_PAYLOAD)

    monkeypatch.setattr(cli, "OpenAICompatibleClient", FakeClient)
    code = cli.main([str(INBOX), "--llm", "--today", "2026-02-16", "--output", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 0
    assert seen["config"].model == "fake-model"
    assert seen["config"].api_key == "fake-key"
    assert "Formato di output" in seen["prompt"]
    assert "engine: llm with rule fallback" in out
    assert "llm fallbacks" not in out

    rows = read_jsonl(tmp_path / "tickets.jsonl")
    assert len(rows) == 10
    assert {row["engine"] for row in rows} == {"llm"}
    assert {row["fallback_reason"] for row in rows} == {None}
    assert {row["summary"] for row in rows} == {FAKE_PAYLOAD["summary"]}


def test_llm_failures_fall_back_per_email(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("HR_TRIAGE_LLM_BASE_URL", "https://llm.example.invalid/v1")
    monkeypatch.setenv("HR_TRIAGE_LLM_MODEL", "fake-model")

    class BrokenClient:
        def __init__(self, config, system_prompt):
            pass

        def triage(self, mail, today):
            raise LLMError("HTTP 500 from https://llm.example.invalid/v1/chat/completions")

    monkeypatch.setattr(cli, "OpenAICompatibleClient", BrokenClient)
    code = cli.main([str(INBOX), "--llm", "--today", "2026-02-16", "--output", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 0
    assert "engine: llm with rule fallback" in out
    assert "llm fallbacks: 10 -> rule engine" in out
    assert "10 emails | 1 need review" in out

    rows = read_jsonl(tmp_path / "tickets.jsonl")
    assert {row["engine"] for row in rows} == {"rules"}
    assert all(row["fallback_reason"].startswith("llm fallback: HTTP 500") for row in rows)
    assert {row["category"] for row in rows} == {
        "ferie",
        "malattia",
        "permesso",
        "cedolino",
        "contratto",
        "rimborso",
        "altro",
    }


def test_partial_llm_success_counts_fallbacks(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("HR_TRIAGE_LLM_BASE_URL", "https://llm.example.invalid/v1")
    monkeypatch.setenv("HR_TRIAGE_LLM_MODEL", "fake-model")

    class FlakyClient:
        def __init__(self, config, system_prompt):
            pass

        def triage(self, mail, today):
            if mail.id.startswith("0001"):
                return dict(FAKE_PAYLOAD)
            raise LLMError("timeout")

    monkeypatch.setattr(cli, "OpenAICompatibleClient", FlakyClient)
    code = cli.main([str(INBOX), "--llm", "--today", "2026-02-16", "--output", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 0
    assert "llm fallbacks: 9 -> rule engine" in out
    rows = read_jsonl(tmp_path / "tickets.jsonl")
    assert rows[0]["engine"] == "llm"
    assert rows[0]["fallback_reason"] is None
    assert all(row["engine"] == "rules" for row in rows[1:])


def test_version_flag(capsys):
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["--version"])
    assert excinfo.value.code == 0
    assert "hr-triage" in capsys.readouterr().out


def test_build_parser_help_lists_flags(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    help_text = capsys.readouterr().out
    for flag in ("--output", "--today", "--offline", "--llm"):
        assert flag in help_text
