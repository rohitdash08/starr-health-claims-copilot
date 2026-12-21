import pytest
from pydantic import ValidationError

from document_service.config import Settings


def test_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DOCUMENT_PORT", raising=False)
    assert Settings().port == 8003
    assert Settings().service_name == "document-service"


def test_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOCUMENT_PORT", "9000")
    assert Settings().port == 9000


@pytest.mark.parametrize("value", ["0", "65536", "invalid"])
def test_invalid_port(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("DOCUMENT_PORT", value)
    with pytest.raises(ValidationError):
        Settings()


def test_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DOCUMENT_HOST", raising=False)
    monkeypatch.delenv("DOCUMENT_ENVIRONMENT", raising=False)
    assert Settings().host == "127.0.0.1"
    assert Settings().environment == "local"
    monkeypatch.setenv("DOCUMENT_HOST", "0.0.0.0")
    monkeypatch.setenv("DOCUMENT_ENVIRONMENT", "production")
    assert Settings().host == "0.0.0.0"
    assert Settings().environment == "production"


def test_invalid_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOCUMENT_ENVIRONMENT", "unknown")
    with pytest.raises(ValidationError):
        Settings()


def test_fixed_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOCUMENT_SERVICE_NAME", "other")
    with pytest.raises(ValidationError):
        Settings()
