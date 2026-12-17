"""Command line entry point: ``hr-triage``."""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from . import __version__
from .llm import LLMConfig, OpenAICompatibleClient, load_system_prompt
from .mail import EmailLoadError, discover_files, load_emails
from .output import render_summary, write_outputs
from .triage import triage_batch


def _parse_today(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"expected YYYY-MM-DD, got {value!r}") from exc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hr-triage",
        description=(
            "Triage Italian HR/payroll emails (.eml or .txt) into structured tickets "
            "and write tickets.csv, tickets.jsonl and summary.md."
        ),
    )
    parser.add_argument(
        "input",
        help="an .eml/.txt file or a directory containing .eml/.txt files",
    )
    parser.add_argument(
        "-o",
        "--output",
        default="triage-output",
        help="directory for tickets.csv, tickets.jsonl and summary.md (default: triage-output)",
    )
    parser.add_argument(
        "--today",
        type=_parse_today,
        default=None,
        metavar="YYYY-MM-DD",
        help=(
            "reference date used to resolve relative dates like "
            "'lunedi prossimo' (default: today)"
        ),
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--offline",
        action="store_true",
        help="force the deterministic rule engine (this is also the default)",
    )
    mode.add_argument(
        "--llm",
        action="store_true",
        help=(
            "use the LLM engine (OpenAI-compatible endpoint from HR_TRIAGE_LLM_* env vars); "
            "falls back to the rule engine per email on any error"
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    today = args.today or date.today()
    engine = "llm" if args.llm else "rules"

    input_path = Path(args.input)
    try:
        paths = discover_files(input_path)
    except (FileNotFoundError, EmailLoadError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if not paths:
        print(f"error: no .eml or .txt files found in {input_path}", file=sys.stderr)
        return 2
    try:
        emails = load_emails(paths)
    except (EmailLoadError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    client: OpenAICompatibleClient | None = None
    if engine == "llm":
        config = LLMConfig.from_env()
        if config is None:
            print(
                "error: --llm requires HR_TRIAGE_LLM_BASE_URL and HR_TRIAGE_LLM_MODEL "
                "(and HR_TRIAGE_LLM_API_KEY when the endpoint needs one)",
                file=sys.stderr,
            )
            return 2
        try:
            prompt = load_system_prompt()
        except FileNotFoundError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        client = OpenAICompatibleClient(config, prompt)

    tickets = triage_batch(emails, today, engine=engine, llm_client=client)
    try:
        written = write_outputs(
            tickets,
            args.output,
            today=today,
            engine=engine,
            input_label=str(input_path),
        )
    except OSError as exc:
        print(f"error: cannot write output: {exc}", file=sys.stderr)
        return 1

    print(render_summary(tickets, today=today, engine=engine))
    print()
    print("wrote: " + ", ".join(str(path) for path in written))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
