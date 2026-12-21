import pytest
from pydantic import ValidationError

from adjudication_service.config import Settings


def test_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ADJUDICATION_PORT", raising=False)
    assert Settings().port == 8005
    assert Settings().service_name == "adjudication-service"


def test_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADJUDICATION_PORT", "9000")
    assert Settings().port == 9000


@pytest.mark.parametrize("value", ["0", "65536", "invalid"])
def test_invalid_port(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("ADJUDICATION_PORT", value)
    with pytest.raises(ValidationError):
        Settings()


def test_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ADJUDICATION_HOST", raising=False)
    monkeypatch.delenv("ADJUDICATION_ENVIRONMENT", raising=False)
    assert Settings().host == "127.0.0.1"
    assert Settings().environment == "local"
    monkeypatch.setenv("ADJUDICATION_HOST", "0.0.0.0")
    monkeypatch.setenv("ADJUDICATION_ENVIRONMENT", "production")
    assert Settings().host == "0.0.0.0"
    assert Settings().environment == "production"


def test_invalid_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADJUDICATION_ENVIRONMENT", "unknown")
    with pytest.raises(ValidationError):
        Settings()


def test_fixed_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADJUDICATION_SERVICE_NAME", "other")
    with pytest.raises(ValidationError):
        Settings()
