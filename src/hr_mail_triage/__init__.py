"""HR mail triage agent: turn Italian HR/payroll emails into structured tickets."""

from .llm import LLMConfig, LLMError, LLMResponseError, OpenAICompatibleClient, load_system_prompt
from .mail import EmailMessage, discover_files, load_email, load_emails
from .models import CATEGORIES, PRIORITIES, SchemaError, Ticket, validate_llm_payload
from .rules import triage_rules
from .triage import run_pipeline, triage_batch, triage_one

__version__ = "0.1.0"

__all__ = [
    "CATEGORIES",
    "PRIORITIES",
    "EmailMessage",
    "LLMConfig",
    "LLMError",
    "LLMResponseError",
    "OpenAICompatibleClient",
    "SchemaError",
    "Ticket",
    "__version__",
    "discover_files",
    "load_email",
    "load_emails",
    "load_system_prompt",
    "run_pipeline",
    "triage_batch",
    "triage_one",
    "triage_rules",
    "validate_llm_payload",
]
