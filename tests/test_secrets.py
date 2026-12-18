import keyring
import pytest

from asmr_agent import secrets


@pytest.fixture(autouse=True)
def no_keychain(monkeypatch):
    monkeypatch.setattr(keyring, "get_password", lambda service, name: None)


def test_reads_environment(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "env-value")
    assert secrets.get_secret("ANTHROPIC_API_KEY") == "env-value"


def test_falls_back_to_keychain(monkeypatch):
    monkeypatch.delenv("X_API_KEY", raising=False)
    monkeypatch.setattr(
        keyring, "get_password",
        lambda service, name: "kc-value" if (service, name) == ("asmr_agent", "X_API_KEY") else None,
    )
    assert secrets.get_secret("X_API_KEY") == "kc-value"


def test_missing_required_raises_without_value(monkeypatch):
    monkeypatch.delenv("SMTP_PASSWORD", raising=False)
    with pytest.raises(secrets.MissingSecretError, match="SMTP_PASSWORD"):
        secrets.get_secret("SMTP_PASSWORD")


def test_missing_optional_returns_none(monkeypatch):
    monkeypatch.delenv("SMTP_PASSWORD", raising=False)
    assert secrets.get_secret("SMTP_PASSWORD", required=False) is None
