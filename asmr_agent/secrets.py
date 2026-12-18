"""Load API keys and tokens from the environment, an untracked .env, or the macOS Keychain.

Lookup order for each name:
1. Process environment variable (includes values loaded from `.env` at the project root).
2. macOS Keychain, service "asmr_agent", account = the secret name.

Secret values are never logged or included in error messages.
"""

from __future__ import annotations

import os
from pathlib import Path

import keyring
from dotenv import load_dotenv

KEYCHAIN_SERVICE = "asmr_agent"
PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Names the agent knows about. Each is read only when the step that needs it runs.
KNOWN_SECRETS = (
    "ANTHROPIC_API_KEY",       # concept writer
    "SMTP_USERNAME",           # approval and alert emails
    "SMTP_PASSWORD",
    "APPROVAL_SIGNING_KEY",    # signs Approve / Edit / Reject tokens
    "YOUTUBE_CLIENT_SECRET_JSON",
    "YOUTUBE_REFRESH_TOKEN",
    "X_API_KEY",
    "X_API_SECRET",
    "X_ACCESS_TOKEN",
    "X_ACCESS_TOKEN_SECRET",
)

_dotenv_loaded = False


class MissingSecretError(RuntimeError):
    pass


def _load_dotenv_once() -> None:
    global _dotenv_loaded
    if not _dotenv_loaded:
        load_dotenv(PROJECT_ROOT / ".env", override=False)
        _dotenv_loaded = True


def get_secret(name: str, *, required: bool = True) -> str | None:
    """Return the secret called `name`, or raise MissingSecretError if required and not found."""
    _load_dotenv_once()
    value = os.environ.get(name)
    if not value:
        try:
            value = keyring.get_password(KEYCHAIN_SERVICE, name)
        except keyring.errors.KeyringError:
            value = None
    if not value and required:
        raise MissingSecretError(
            f"Secret {name} not found. Set it in .env or run: "
            f"security add-generic-password -s {KEYCHAIN_SERVICE} -a {name} -w"
        )
    return value or None
