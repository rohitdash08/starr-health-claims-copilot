import pytest
from pydantic import ValidationError

from integration_service.config import Settings


def test_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INTEGRATION_PORT", raising=False)
    assert Settings().port == 8006
    assert Settings().service_name == "integration-service"


def test_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTEGRATION_PORT", "9000")
    assert Settings().port == 9000


@pytest.mark.parametrize("value", ["0", "65536", "invalid"])
def test_invalid_port(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("INTEGRATION_PORT", value)
    with pytest.raises(ValidationError):
        Settings()


def test_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INTEGRATION_HOST", raising=False)
    monkeypatch.delenv("INTEGRATION_ENVIRONMENT", raising=False)
    assert Settings().host == "127.0.0.1"
    assert Settings().environment == "local"
    monkeypatch.setenv("INTEGRATION_HOST", "0.0.0.0")
    monkeypatch.setenv("INTEGRATION_ENVIRONMENT", "production")
    assert Settings().host == "0.0.0.0"
    assert Settings().environment == "production"


def test_invalid_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTEGRATION_ENVIRONMENT", "unknown")
    with pytest.raises(ValidationError):
        Settings()


def test_fixed_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTEGRATION_SERVICE_NAME", "other")
    with pytest.raises(ValidationError):
        Settings()
