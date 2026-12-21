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
