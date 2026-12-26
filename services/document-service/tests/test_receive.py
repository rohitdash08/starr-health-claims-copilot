from io import BytesIO
from unittest.mock import Mock

import httpx
import pytest
from PIL import Image, UnidentifiedImageError
from pypdf import PdfWriter

from document_service.receive import download, inspect_file


def test_multipage_pdf() -> None:
    output = BytesIO()
    writer = PdfWriter()
    for _ in range(2):
        writer.add_blank_page(width=20, height=20)
    writer.write(output)
    assert inspect_file(output.getvalue()) == ("pdf", 2)


def test_photo() -> None:
    output = BytesIO()
    Image.new("RGB", (4, 4)).save(output, "JPEG")
    assert inspect_file(output.getvalue()) == ("jpeg", 1)


def test_invalid_content() -> None:
    with pytest.raises(UnidentifiedImageError):
        inspect_file(b"<html>Access denied</html>")


@pytest.mark.parametrize(
    "blocked",
    [
        "127.0.0.1",
        "10.2.3.4",
        "192.168.1.1",
        "172.16.0.5",
        "169.254.169.254",
        "100.100.100.200",
        "168.63.129.16",
        "0.0.0.0",
        "224.0.0.1",
        "::1",
        "fd00:ec2::254",
        "fe80::1",
        "::ffff:169.254.169.254",
        "64:ff9b::a9fe:a9fe",
        "2002:7f00:1::",
    ],
)
def test_reject_mixed_answers_before_connect(
    monkeypatch: pytest.MonkeyPatch, blocked: str
) -> None:
    monkeypatch.setenv("EVAL_FILE_ORIGINS", "https://files.example")
    lookup = Mock(
        return_value=[(2, 1, 6, "", (ip, 443)) for ip in ["8.8.8.8", blocked]]
    )
    monkeypatch.setattr("socket.getaddrinfo", lookup)
    send = Mock(side_effect=AssertionError("Unexpected network request"))
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", send)
    with pytest.raises(ValueError, match="Unsafe document destination"):
        download("https://files.example/test", 100)
    send.assert_not_called()


@pytest.mark.parametrize("status", [200, 302, 307])
def test_pinned_signed_download(monkeypatch: pytest.MonkeyPatch, status: int) -> None:
    monkeypatch.setenv(
        "EVAL_FILE_ORIGINS", "https://one.example,https://files.example:8443"
    )
    lookup = Mock(side_effect=[[(2, 1, 6, "", ("8.8.8.8", 8443))]])
    monkeypatch.setattr("socket.getaddrinfo", lookup)
    sent: list[httpx.Request] = []

    def handle(self: httpx.HTTPTransport, request: httpx.Request) -> httpx.Response:
        sent.append(request)
        assert request.url.host == "8.8.8.8" and request.url.port == 8443
        assert request.headers["Host"] == "files.example:8443"
        assert request.extensions["sni_hostname"] == "files.example"
        assert request.url.raw_path == b"/bill.pdf?sig=a%2Fb+Z&k=x&k=y"
        assert "X-Intake-Key" not in request.headers
        return httpx.Response(
            status,
            headers={"location": "https://one.example/other"},
            stream=httpx.ByteStream(b"file"),
        )

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
    url = "https://files.example:8443/bill.pdf?sig=a%2Fb+Z&k=x&k=y"
    if status == 200:
        assert download(url, 4) == b"file"
    else:
        with pytest.raises(httpx.HTTPStatusError):
            download(url, 4)
    assert len(sent) == 1
    lookup.assert_called_once()
