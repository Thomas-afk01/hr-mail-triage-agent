# hr-mail-triage-agent

[![CI](https://github.com/Thomas-afk01/hr-mail-triage-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/Thomas-afk01/hr-mail-triage-agent/actions/workflows/ci.yml)

**Turn an Italian HR/payroll inbox into a clean, structured ticket queue — offline by default, with an optional LLM engine and a deterministic rule engine as the safety net.**

`hr-triage` reads `.eml` and `.txt` emails, classifies each one, extracts the dates and the employee, assigns a priority, decides whether a human must look at it, and writes `tickets.csv`, `tickets.jsonl` and a markdown summary. Zero runtime dependencies: Python standard library only.

---

## The problem

A payroll/HR ops team shares one inbox: `amministrazione@example.com`. Every day it receives a mix of Italian emails — holiday requests, sick-leave notices with INPS certificate numbers, Legge 104 permits, "I can't see my payslip" questions, contract renewals, expense claims — plus a fair amount of vague messages that are none of the above.

Doing triage by hand is slow, error-prone and hard to hand over:

- urgent items (an unpaid salary, a sick leave starting today, a contract expiring in two weeks) sit in the same pile as "no hurry" requests;
- dates are written in every format imaginable — `dal 3 al 7 marzo`, `16/02/2026`, `lunedì prossimo` — and get retyped into spreadsheets by hand;
- whoever picks up the inbox next cannot tell why a message was considered urgent, or whether it was already reviewed;
- sending employee data to a cloud LLM to "just classify it" is often a non-starter for privacy reasons.

This tool sits at the triage step: it turns each email into one row that says *what it is, for whom, when, how urgent, and whether a person still needs to check it* — with an explicit reason for every flag, and with the raw email kept local unless someone explicitly opts into LLM mode.

## Features

- **One ticket per email** — id, received_at, employee_name, category, priority, start_date, end_date, summary, needs_human_review, review_rationale, engine, confidence, fallback_reason.
- **7 categories**: `ferie`, `malattia`, `permesso`, `cedolino`, `contratto`, `rimborso`, `altro`.
- **4 priorities**: `low`, `normal`, `high`, `urgent` — from explicit cues ("urgente", "scadenza", "senza fretta") plus a date-proximity bump for absences starting now.
- **Italian date parsing** resolved against `--today`: `dal 3 al 7 marzo`, `dal 29 aprile al 5 maggio`, `3-7 marzo`, `dal 16/02/2026 al 18/02/2026`, `16/02/2026`, `24/02`, `15 marzo 2026`, `lunedì prossimo`, `prossimo venerdì`, `domani`, `dopodomani`, `da oggi`, `la prossima settimana`.
- **Two engines**:
  - a deterministic **rule engine** (weighted Italian keyword tables, regex date parsing, confidence scoring, review reasons) — the default, no network;
  - an optional **LLM engine** for any OpenAI-compatible `/v1/chat/completions` endpoint, with a system prompt in `prompts/triage_system.md`, strict JSON schema validation, **one repair retry** on malformed output and **automatic per-email fallback** to the rule engine on any error.
- **Batch or single-file input** (`.eml` and `.txt`), `--output` directory, `--offline` / `--llm` flags, `--today YYYY-MM-DD` for reproducible dates.
- **Human-review rationale** on every ticket: flagged tickets list exactly what is missing or ambiguous; clean tickets state why they are ready.
- **Outputs**: `tickets.csv` (spreadsheet-friendly), `tickets.jsonl` (one JSON object per line, pipe into anything), `summary.md` (counts + table), plus a fixed-width summary table printed to the terminal.
- **202 tests, no network** (the LLM transport is injected and faked), CI on Python 3.11 / 3.12 / 3.13, ruff-clean.

## Quickstart

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/Thomas-afk01/hr-mail-triage-agent.git
cd hr-mail-triage-agent
uv sync

# Triage the bundled demo inbox, offline, with a fixed reference date
uv run hr-triage examples/inbox --offline --today 2026-02-16 --output examples/output
```

No installation? Run it as a module with the same arguments: `uv run python -m hr_mail_triage ...`.

Common invocations:

```bash
# one email
uv run hr-triage examples/inbox/0002-malattia-certificato.eml --today 2026-02-16 --output out

# real date (default): relative dates like "lunedì prossimo" resolve against today
uv run hr-triage ~/Downloads/hr-inbox --offline --output triage-output

# LLM engine (see "LLM engine" below for the env vars)
uv run hr-triage ~/Downloads/hr-inbox --llm --output triage-output
```

CLI options:

| Option | Meaning |
| --- | --- |
| `INPUT` | an `.eml`/`.txt` file, or a directory of them (non-recursive, sorted by filename, dotfiles ignored) |
| `-o, --output DIR` | where to write `tickets.csv`, `tickets.jsonl`, `summary.md` (default: `triage-output`) |
| `--today YYYY-MM-DD` | reference date for relative dates (default: today) |
| `--offline` | force the deterministic rule engine (also the default) |
| `--llm` | use the LLM engine, with per-email fallback to rules |
| `--version` | print the version |

`--offline` and `--llm` are mutually exclusive; the default is offline. Exit codes: `0` success, `1` I/O or parse failure while processing, `2` usage error (missing input, empty directory, invalid `--today`, `--llm` without configuration).

## Example run

The command below is exactly what produced the committed files in [`examples/output/`](examples/output). `2026-02-16` is a Monday, which makes `lunedì prossimo` in the demo inbox resolve to `2026-02-23`.

```console
$ uv run hr-triage examples/inbox --offline --today 2026-02-16 --output examples/output
id                           employee          category   priority  start       end         review  engine  conf
---------------------------  ----------------  ---------  --------  ----------  ----------  ------  ------  ----
0001-ferie-marzo             Giulia Bianchi    ferie      normal    2026-03-03  2026-03-07  no      rules   0.85
0002-malattia-certificato    Marco Rossi       malattia   high      2026-02-16  2026-02-18  no      rules   0.85
0003-permesso-legge104       Anna Verdi        permesso   normal    2026-02-23  2026-02-23  no      rules   0.85
0004-cedolino-gennaio        Luca Ferrari      cedolino   low       -           -           no      rules   0.75
0005-contratto-rinnovo       Francesca Romano  contratto  high      2026-03-31  2026-03-31  no      rules   0.90
0006-rimborso-trasferta      Davide Colombo    rimborso   normal    2026-02-10  2026-02-10  no      rules   0.85
0007-ferie-ponte-maggio      Paolo Marino      ferie      low       2026-04-29  2026-05-05  no      rules   0.90
0008-sollecito-stipendio     Chiara Lombardi   cedolino   urgent    2026-01-27  2026-01-27  no      rules   0.90
0009-richiesta-generica      -                 altro      low       -           -           yes     rules   0.25
0010-permesso-visita-medica  Stefano Greco     permesso   normal    2026-02-24  2026-02-24  no      rules   0.85
10 emails | 1 need review | engine: rules (offline) | today: 2026-02-16
by category: ferie=2, malattia=1, permesso=2, cedolino=2, contratto=1, rimborso=1, altro=1
by priority: low=3, normal=4, high=2, urgent=1

wrote: examples/output/tickets.csv, examples/output/tickets.jsonl, examples/output/summary.md
```

Results at a glance:

| ID | Employee | Category | Priority | Start | End | Review | Engine | Conf. | Summary |
| --- | --- | --- | --- | --- | --- | --- | --- | ---: | --- |
| `0001-ferie-marzo` | Giulia Bianchi | ferie | normal | 2026-03-03 | 2026-03-07 | no | rules | 0.85 | Richiesta ferie dal 3 marzo 2026 al 7 marzo 2026. |
| `0002-malattia-certificato` | Marco Rossi | malattia | high | 2026-02-16 | 2026-02-18 | no | rules | 0.85 | Comunicazione di malattia dal 16 febbraio 2026 al 18 febbraio 2026. |
| `0003-permesso-legge104` | Anna Verdi | permesso | normal | 2026-02-23 | 2026-02-23 | no | rules | 0.85 | Richiesta permesso per il 23 febbraio 2026. |
| `0004-cedolino-gennaio` | Luca Ferrari | cedolino | low | - | - | no | rules | 0.75 | Richiesta relativa a cedolino/stipendio. |
| `0005-contratto-rinnovo` | Francesca Romano | contratto | high | 2026-03-31 | 2026-03-31 | no | rules | 0.90 | Richiesta relativa al contratto di lavoro per il 31 marzo 2026. |
| `0006-rimborso-trasferta` | Davide Colombo | rimborso | normal | 2026-02-10 | 2026-02-10 | no | rules | 0.85 | Richiesta di rimborso spese per il 10 febbraio 2026. |
| `0007-ferie-ponte-maggio` | Paolo Marino | ferie | low | 2026-04-29 | 2026-05-05 | no | rules | 0.90 | Richiesta ferie dal 29 aprile 2026 al 5 maggio 2026. |
| `0008-sollecito-stipendio` | Chiara Lombardi | cedolino | urgent | 2026-01-27 | 2026-01-27 | no | rules | 0.90 | Richiesta relativa a cedolino/stipendio per il 27 gennaio 2026. |
| `0009-richiesta-generica` | - | altro | low | - | - | **yes** | rules | 0.25 | Messaggio da classificare: «avrei bisogno di un'informazione: è possibile avere un appuntamento con qualcuno…» |
| `0010-permesso-visita-medica` | Stefano Greco | permesso | normal | 2026-02-24 | 2026-02-24 | no | rules | 0.85 | Richiesta permesso per il 24 febbraio 2026. |

What the demo exercises:

| Email | What it covers |
| --- | --- |
| `0001-ferie-marzo.eml` | month range `dal 3 al 7 marzo 2026` from a full self-introduction |
| `0002-malattia-certificato.eml` | `da oggi, 16/02/2026, fino al 18/02/2026`; two explicit dates; `high` from the date bump (sick leave starting today) |
| `0003-permesso-legge104.eml` | relative weekday `lunedì prossimo` → 2026-02-23; Legge 104 keywords |
| `0004-cedolino-gennaio.eml` | no dates at all; "senza fretta" → `low`; no review needed despite missing dates (cedolino does not require them) |
| `0005-contratto-rinnovo.eml` | `31/03/2026`; "scade" → `high`; "prossima settimana" must not override the explicit date |
| `0006-rimborso-trasferta.eml` | a past single date (`10/02/2026`) that must **not** bump the priority |
| `0007-ferie-ponte-maggio.eml` | cross-month range `dal 29 aprile al 5 maggio 2026`; "non è urgente / nessuna fretta" → `low` |
| `0008-sollecito-stipendio.eml` | urgency keywords in subject and body → `urgent`; `27 gennaio` resolved to 2026-01-27 |
| `0009-richiesta-generica.eml` | unknown category → `altro`, no employee name, low confidence → `needs_human_review: true` |
| `0010-permesso-visita-medica.eml` | `24/02/2026` with a time (`10:00`) that must not be parsed as a date |

All ten emails are **synthetic**: `example.com` addresses, invented names and INPS numbers, and an `X-Synthetic: true` header in every file.

Sample JSONL record (real line from `examples/output/tickets.jsonl`):

```json
{"id": "0004-cedolino-gennaio", "received_at": "2026-02-17T08:20:00+01:00", "employee_name": "Luca Ferrari", "category": "cedolino", "priority": "low", "start_date": null, "end_date": null, "summary": "Richiesta relativa a cedolino/stipendio.", "needs_human_review": false, "review_rationale": "Nessuna revisione necessaria: categoria 'cedolino' con confidenza 0.75, dipendente identificato, priorità esplicita nel testo.", "engine": "rules", "confidence": 0.75, "fallback_reason": null}
```

CSV columns, in order:

```text
id,received_at,employee_name,category,priority,start_date,end_date,summary,needs_human_review,review_rationale,engine,confidence,fallback_reason
```

Booleans are lowercase `true`/`false` in both formats; empty cells in CSV mean `null`; `confidence` is written with two decimals.

## Output schema

| Field | Type | Notes |
| --- | --- | --- |
| `id` | string | lowercase filename stem (e.g. `0001-ferie-marzo`); duplicate stems in a batch get `-2`, `-3` suffixes |
| `received_at` | string | ISO 8601 from the `Date` header (e.g. `2026-02-16T09:12:00+01:00`); file mtime for `.txt` or `.eml` without a date |
| `employee_name` | string \| null | full name from the `From` display name, a self-introduction ("sono …") or the signature |
| `category` | enum | `ferie` \| `malattia` \| `permesso` \| `cedolino` \| `contratto` \| `rimborso` \| `altro` |
| `priority` | enum | `low` \| `normal` \| `high` \| `urgent` |
| `start_date` | ISO date \| null | `YYYY-MM-DD` |
| `end_date` | ISO date \| null | equals `start_date` for single-day items |
| `summary` | string | short Italian sentence; templates in rule mode, model-written in LLM mode |
| `needs_human_review` | boolean | true if a person should look at the ticket before acting |
| `review_rationale` | string | why review is (or is not) needed |
| `engine` | enum | `rules` or `llm` — the engine that actually produced the ticket |
| `confidence` | number | `0.00`–`1.00`; heuristic, capped at `0.90` in rule mode |
| `fallback_reason` | string \| null | set when LLM mode fell back to rules for this email (e.g. `llm fallback: HTTP 500 …`) |

Schema keys and the CLI are in English; the ticket *text* (`summary`, `review_rationale`) is in Italian because it is read by the Italian HR team and matches the language of the inbox. The rule engine's summaries are template-based and deliberately plain; LLM mode produces more specific ones.

## Demo inbox

| File | From | Exercises |
| --- | --- | --- |
| `0001-ferie-marzo.eml` | Giulia Bianchi | ferie, `dal 3 al 7 marzo 2026` |
| `0002-malattia-certificato.eml` | Marco Rossi | malattia, `16/02/2026`–`18/02/2026`, INPS certificate number (12 digits must not parse as a date) |
| `0003-permesso-legge104.eml` | Anna Verdi | permesso, `lunedì prossimo` |
| `0004-cedolino-gennaio.eml` | Luca Ferrari | cedolino, `low`, no dates |
| `0005-contratto-rinnovo.eml` | Francesca Romano | contratto, `31/03/2026`, `high` |
| `0006-rimborso-trasferta.eml` | Davide Colombo | rimborso, past date, no priority bump |
| `0007-ferie-ponte-maggio.eml` | Paolo Marino | ferie, cross-month range, explicit `low` |
| `0008-sollecito-stipendio.eml` | Chiara Lombardi | cedolino, `urgent`, `27 gennaio` |
| `0009-richiesta-generica.eml` | M. Neri | `altro`, review flag, no employee name |
| `0010-permesso-visita-medica.eml` | Stefano Greco | permesso, `24/02/2026` next to `10:00` |

## Architecture

```text
 examples/inbox/*.eml | *.txt
            |
            v
 +--------------------------------------------------+
 | mail.py   discover files, parse MIME, decode     |
 |           charsets, HTML -> text, keep bodies    |
 +------------------------+-------------------------+
                          |
                          v
 +--------------------------------------------------+
 | EmailMessage  (id, sender, subject,              |
 |                received_at, body)                |
 +------------------------+-------------------------+
                          |
          engine="rules"  |  engine="llm" (--llm)
     +--------------------+---------------------+
     |                                          |
     v                                          v
 +-----------------------------+   +--------------------------------+
 | rules.py  (offline)         |   | llm.py                         |
 |  - weighted IT keywords     |   |  - prompts/triage_system.md    |
 |  - dates.py: IT date parser |   |  - POST /v1/chat/completions   |
 |  - priority + confidence    |   |  - strict JSON schema check    |
 |  - review reasons, summary  |   |  - one repair retry            |
 +--------------+--------------+   +---------------+----------------+
                |                                  |
                |                    on any error  |
                |                                  v
                |                  +--------------------------------+
                |                  | fallback -> rules.py           |
                |                  | engine="rules" + fallback_reason|
                |                  +---------------+----------------+
                |                                  |
                +------------------+---------------+
                                   |
                                   v
                    +-----------------------------+
                    | Ticket (validated dataclass)|
                    +--------------+--------------+
                                   |
                                   v
     output.py -> tickets.csv | tickets.jsonl | summary.md
     cli.py    -> fixed-width summary table on stdout
```

| Module | Responsibility |
| --- | --- |
| `src/hr_mail_triage/mail.py` | discover, load and normalise `.eml` / `.txt` emails (MIME, charsets, HTML-only bodies, quoted replies, unique ids) |
| `src/hr_mail_triage/textutil.py` | accent-insensitive `fold()`, quote stripping, whitespace handling |
| `src/hr_mail_triage/dates.py` | Italian date and date-range extraction resolved against a reference date |
| `src/hr_mail_triage/rules.py` | keyword scoring, priority, employee name, confidence, review reasons, summary templates |
| `src/hr_mail_triage/llm.py` | env config, prompt loading, OpenAI-compatible client, JSON parsing/validation, repair retry, payload→ticket |
| `src/hr_mail_triage/models.py` | `Ticket` dataclass and strict `validate_llm_payload()` schema |
| `src/hr_mail_triage/triage.py` | per-email engine selection and fallback, batch pipeline |
| `src/hr_mail_triage/output.py` | CSV, JSONL, markdown summary, console table |
| `src/hr_mail_triage/cli.py` | `hr-triage` argument parsing, orchestration, exit codes |
| `prompts/triage_system.md` | Italian system prompt for the LLM engine |

## The rule engine (offline, deterministic)

**Categories.** Each category has a weighted keyword table (primary cue `3.0`, secondary cues `1.0`–`2.0`). The highest total score wins; ties break in the order `ferie`, `malattia`, `permesso`, `cedolino`, `contratto`, `rimborso`; no match at all gives `altro`. Examples: `ferie` (3.0) + `giorni di ferie` (2.0); `malattia` (3.0) + `certificato medico` (2.0); `permesso` (3.0) + `legge 104` (2.0) + `visita medica` (2.0); `cedolino`/`stipendio`/`busta paga`; `contratto`/`rinnovo`/`tempo determinato`; `rimborso`/`nota spese`/`trasferta`. Matching is case- and accent-insensitive, on word boundaries, over the subject plus the body with quoted replies removed. The full tables are at the top of `rules.py`.

**Priority.**

1. Negative low markers are matched first and masked out: `non urgente`, `non è urgente`, `senza fretta`, `nessuna fretta`, `con calma`, `quando possibile`, `quando avete tempo`, `a titolo informativo`, …
2. Then urgency keywords on the remaining text: `urgente`, `urgenza`, `improrogabile`, `entro oggi`, `sollecito urgente` → `urgent`; then `sollecito`, `scadenza`, `scade`, `al più presto`, `prioritario`, `importante`, `entro domani` → `high`.
3. If nothing explicit was said: an absence (`ferie`, `malattia`, `permesso`) starting between 7 days ago and the next 1–2 days (1 for malattia, 2 otherwise) is bumped to `high` — sick leave starting today should not wait. Everything else is `normal`.

**Dates** (`--today` as reference; everything is computed relative to it so results are reproducible):

| Form | Example | Result (today = 2026-02-16) |
| --- | --- | --- |
| same-month range | `dal 3 al 7 marzo` | 2026-03-03 → 2026-03-07 |
| two-month range | `dal 29 aprile al 5 maggio` | 2026-04-29 → 2026-05-05 |
| two-month range across New Year | `dal 28 dicembre al 3 gennaio` | 2026-12-28 → 2027-01-03 |
| range with repeated month | `dal 3 marzo al 7 marzo 2026` | 2026-03-03 → 2026-03-07 |
| shorthand range | `3-7 marzo`, `dal 3 marzo al 7` | 2026-03-03 → 2026-03-07 |
| numeric range | `dal 16/02/2026 al 18/02/2026` | 2026-02-16 → 2026-02-18 |
| numeric | `16/02/2026`, `16-02-2026`, `16.02.2026`, `24/02`, `2026-03-31` | single date |
| day + month name | `15 marzo`, `15 marzo 2026` | single date |
| weekday | `lunedì`, `venerdì prossimo`, `prossimo martedì` | next occurrence; `prossimo` skips today |
| relative | `da oggi`, `domani`, `dopodomani` | today / +1 / +2 (`oggi` only counts with a preposition like `da`, `entro`, `per`, `il`) |
| next week | `la prossima settimana` | Monday–Friday of next week |

Precedence is ranges > explicit single dates > weekdays > relative words > "prossima settimana". If several single dates appear, `start_date` is the earliest and `end_date` the latest. A year is inferred from `--today`; a date more than 60 days in the past rolls over to the next year (so "il 10 febbraio" received on 16 February stays in the current year, while "il 15 marzo" in November becomes next year). Impossible dates (`31/02/2026`, `31 febbraio`) and number noise (`104/92`, `art. 5/2026`, 12-digit INPS protocol numbers) are ignored.

**Employee name.** From the `From` display name if it looks like a full name; otherwise from self-introductions (`sono …`, `mi chiamo …`); otherwise from the signature (last five non-empty lines). Stop-lists reject things like "Risorse Umane" or "Cordiali Saluti", and abbreviations such as `M. Neri` are not treated as full names.

**Confidence** is a transparent heuristic, not a calibrated probability:

```text
0.20 base
+ up to 0.40 for category keyword evidence (0.14 per keyword-weight point)
+ 0.15 if any date was extracted
+ 0.10 if the employee was identified
+ 0.05 if the priority was stated explicitly
capped at 0.90
```

**Human review** is requested when any of these hold: category is `altro`; confidence < 0.60; the category is `ferie`, `malattia` or `permesso` and no date was found; no employee name was identified. Each triggered condition is listed in `review_rationale`; clean tickets get a short "Nessuna revisione necessaria: …" sentence with the same facts.

## The LLM engine

Opt in with `--llm`. Configuration comes from the environment (no config files, no secrets on disk):

| Variable | Required | Notes |
| --- | --- | --- |
| `HR_TRIAGE_LLM_BASE_URL` | yes | includes the version prefix, e.g. `https://api.openai.com/v1`; the client POSTs to `{base_url}/chat/completions` |
| `HR_TRIAGE_LLM_MODEL` | yes | model name passed through untouched |
| `HR_TRIAGE_LLM_API_KEY` | no | sent as `Authorization: Bearer …` only when non-empty (local servers often need none) |
| `HR_TRIAGE_LLM_TIMEOUT` | no | seconds, default `30` |
| `OPENAI_BASE_URL`, `OPENAI_MODEL`, `OPENAI_API_KEY` | — | accepted as fallbacks if the `HR_TRIAGE_*` names are unset |
| `HR_TRIAGE_PROMPT_PATH` | no | overrides the built-in prompt file |

```bash
export HR_TRIAGE_LLM_BASE_URL="https://api.openai.com/v1"
export HR_TRIAGE_LLM_MODEL="your-model"
export HR_TRIAGE_LLM_API_KEY="sk-…"
uv run hr-triage ~/Downloads/hr-inbox --llm --output triage-output
```

What happens for each email:

1. `llm.py` sends two messages: the system prompt from `prompts/triage_system.md` (Italian; defines the categories, priorities, date rules, review criteria and the exact JSON keys) and a user message with the reference date and the email (`File`, `Da`, `Oggetto`, `Data ricezione`, body truncated at 6 000 characters). Request body: `model`, `messages`, `temperature: 0`.
2. The reply's `choices[0].message.content` is parsed as JSON. Markdown code fences and short prose around the object are tolerated; the object itself must then pass `validate_llm_payload()` **strictly**: exact key set (unknown keys rejected), `category` and `priority` in their enums, `start_date`/`end_date` real ISO dates with `end_date >= start_date`, `needs_human_review` a real boolean, a non-empty `summary` (capped at 200 chars), a `confidence` number in `[0, 1]`, and a non-empty `review_rationale` whenever review is requested. `ticket_from_llm()` then uses the email's id and received_at and marks `engine: "llm"`.
3. **One repair retry.** If the reply is not valid JSON or fails validation, the client sends the original two messages plus the previous answer as an `assistant` message and a short Italian repair instruction quoting the validation error and the exact key list. One retry, never more.
4. **Automatic fallback.** If the second attempt still fails, or anything else goes wrong (connection error, timeout, HTTP 4xx/5xx, non-JSON response body, missing `choices`), the email is triaged by the rule engine instead. The ticket keeps `engine: "rules"` — the engine that actually produced it — and records `fallback_reason` (e.g. `llm fallback: HTTP 500 from …` or `llm fallback: invalid model output after one repair retry: …`). Batch runs continue; one bad email never aborts the run. The summary footer reports how many emails fell back.

Failure matrix:

| Situation | What happens |
| --- | --- |
| `--llm` without base URL or model | error on stderr, exit code `2`, nothing is sent, no files written |
| endpoint unreachable / timeout / DNS / TLS error | that email falls back to rules |
| HTTP 4xx/5xx | that email falls back to rules; the status and a 200-char body excerpt go into `fallback_reason`, never the API key |
| non-JSON response body, missing `choices[0].message.content`, non-string content | that email falls back to rules |
| reply is not valid JSON, or JSON violates the schema | one repair retry, then fallback |

## Privacy notes

- **Emails stay local by default.** The default engine (and `--offline` explicitly) is pure local Python: parsing, date extraction, classification and output writing never open a socket. No telemetry.
- **Nothing leaves the machine unless `--llm` is passed.** In LLM mode the selected endpoint receives, per email: filename, `From`, `Subject`, `Date` header, and the plain-text body (truncated at 6 000 characters). Attachments are never read or sent. HTML is converted to plain text first, and the system prompt is sent as-is.
- **If data must not leave the company**, point `HR_TRIAGE_LLM_BASE_URL` at a self-hosted OpenAI-compatible server (Ollama, LM Studio, vLLM, an internal gateway) and keep the rule engine as the fallback.
- **Secrets stay in the environment.** The API key is only put in the `Authorization` header; it is never written to outputs, summaries or error messages, and `fallback_reason` strips to a bounded message.
- **Outputs are local files** (`tickets.csv`, `tickets.jsonl`, `summary.md`) written only inside `--output`. The tool never connects to a mailbox, so nothing is marked read, forwarded or deleted.
- **The repo ships only synthetic emails**: `example.com` addresses, invented names/numbers, and an `X-Synthetic: true` header in every `.eml`.

## Design decisions & tradeoffs

- **Standard library only.** Zero runtime dependencies means `uv sync` is almost instant, the audit surface is tiny, and the tool runs anywhere Python 3.11+ exists. The cost: the LLM client is ~100 lines of `urllib.request` instead of an SDK, with no streaming, token accounting or provider-specific retries. For a single POST per email that is an acceptable trade; the LLM path is deliberately the smallest part of the codebase.
- **Rules first, LLM opt-in.** A deterministic engine gives reproducible output, explains itself and cannot leak data. The LLM is there for phrasing the rules miss and for richer summaries. The cost: the rule engine's recall depends on its keyword tables, and template summaries are plain. Keyword weights are the main thing to tune per organisation.
- **Why both `--offline` and `--llm`.** The default is already offline. `--offline` makes that intent explicit in scripts and CI and guarantees that a future change to the default cannot silently start sending email content to a network service.
- **Strict LLM schema, one repair.** Unknown keys and out-of-enum values are treated as errors instead of being silently coerced, so model drift surfaces as a repair attempt or a fallback instead of quiet data corruption. One retry bounds latency and cost; persistent failures end up with a human anyway, via the rule ticket and `fallback_reason`.
- **`--today` exists for testability.** Relative Italian dates depend on the current day; injecting the reference date makes `lunedì prossimo` deterministic, lets tests assert exact dates and makes the committed `examples/output/` a golden file that CI checks against a fresh run.
- **Filename stem as id.** Stable, human-readable ids with no database and idempotent reruns; the cost is that renaming a file changes its id (and two files with the same stem get `-2` suffixes).
- **Min–max of single dates.** Multiple explicit dates are collapsed into `start_date = min`, `end_date = max`. This handles "da oggi, 16/02, fino al 18/02" and "il 10 e l'11 marzo" well, but an email that mentions an unrelated date (e.g. "i colleghi l'hanno ricevuto il 27 gennaio") alongside a leave period will widen the range if no explicit range was written. Ranges always win over singles, which removes most of this risk; the remaining cases are a known limitation and a good reason to keep `needs_human_review` in the loop.
- **Confidence is capped at 0.90 and is a heuristic.** It ranks tickets and triggers review; it is not a calibrated probability and should not be read as one. The formula is published above so it can be changed deliberately.
- **Italian ticket text, English schema.** Field names, CLI and README are English; `summary` and `review_rationale` are Italian because the people reading tickets are the Italian HR team. The LLM prompt is Italian for the same reason.
- **`.txt` is a first-class but reduced input.** Plain text has no headers, so `sender` and `subject` are empty, `received_at` is the file mtime, and the name must come from the body or signature. Useful for pasted emails or exports; `.eml` is the richer path.
- **File-based, no mailbox, no database.** The tool is a triage step, not an email client: it does not fetch, reply, label or delete. That keeps failure modes small and makes it easy to place behind whatever ingestion or ticketing system a team already uses.

## Tests

```bash
uv run pytest -q      # 202 tests, no network
uv run ruff check .   # lint
```

| File | Covers |
| --- | --- |
| `tests/test_dates.py` | every supported range/numeric/weekday/relative form, year rollover, invalid and noisy inputs, precedence |
| `tests/test_rules.py` | classification for all 7 categories, priority keywords and masking, date bump, employee name sources, review flags, confidence bounds, quoted replies, `--today` sensitivity |
| `tests/test_schema.py` | valid payload normalisation, defaults, truncation, every rejection path, `Ticket` JSON round-trip |
| `tests/test_llm.py` | request shape and auth header, fenced/prose JSON, malformed JSON → repair → valid, second failure gives up after exactly one retry, HTTP/network/timeout/broken-body errors, env config precedence, prompt building and truncation, prompt loading |
| `tests/test_output.py` | CSV formatting/quoting/booleans/nulls, JSONL round-trip, table rendering and truncation, summary footer counts, markdown summary and pipe escaping, `write_outputs` |
| `tests/test_pipeline.py` | end-to-end offline run on the 10-email demo inbox with exact expected tickets, committed `examples/output/` freshness check, `.eml`/quoted-printable/HTML/no-Date/`.txt` loading, discovery rules, duplicate ids, LLM success/fallback paths, bounded fallback reason |
| `tests/test_cli.py` | offline run, default mode, single file, exit codes, invalid `--today`, mutually exclusive flags, `--llm` without config, LLM success, all-fallback and partial-fallback runs, `--version`, `--help` |

No test touches the network: the LLM transport is a callable injected into `OpenAICompatibleClient` (`sender=`), and the CLI tests replace the client class. CI (`.github/workflows/ci.yml`) runs `ruff check .` and `pytest -q` on Python 3.11, 3.12 and 3.13 with `uv`.

## Roadmap

- Mailbox ingestion (IMAP, Gmail API) with read-only access and idempotent ids (`Message-ID`).
- Configurable keyword tables and priority cues (YAML/JSON), plus per-tenant keyword packs.
- Attachments: detect and name PDFs such as medical certificates, optionally extract text locally.
- Richer extraction: employee number (`matricola`), INPS protocol number, amounts, IBAN-change detection (a fraud-sensitive category of its own).
- More date forms and a configurable holiday calendar (`entro fine mese`, "dopo Pasqua", company closures).
- Local-model presets and a `--llm-base-url` style override for quick experiments with Ollama / LM Studio.
- Assignee suggestions and team routing, plus an optional HTML/desktop view of the summary.
- Reviewer feedback loop: record corrections from the CSV and use them to tune keyword weights.

## License

[MIT](LICENSE) — Copyright (c) 2026 Thomas
