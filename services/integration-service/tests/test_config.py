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
