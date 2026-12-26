import pytest

from document_service.file_origins import document_url, trusted_origins


def test_origin_precedence_and_signed_urls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("EVAL_FILE_ORIGINS", raising=False)
    monkeypatch.setenv("EVAL_FILE_ORIGIN", "https://legacy.example/")
    assert trusted_origins() == {("https", "legacy.example", 443)}
    monkeypatch.setenv(
        "EVAL_FILE_ORIGINS", "HTTPS://A.example:443/, https://b.example:8443"
    )
    allowed = trusted_origins()
    assert document_url("https://a.example/doc", allowed).port is None
    signed = "https://B.example:8443/x%2Fy?a=1&a=2&sig=a%2Fb%3D+Z"
    assert document_url(signed, allowed).raw_path == b"/x%2Fy?a=1&a=2&sig=a%2Fb%3D+Z"
    with pytest.raises(ValueError):
        document_url("https://legacy.example/doc", allowed)


@pytest.mark.parametrize(
    "bad",
    [
        "",
        " ",
        ",https://b.example",
        "https://a.example,",
        "https://a.example,http://b.example",
        "https://*.example",
        "https://a.example/path",
        "https://a.example?x",
        "https://a.example#",
        "https://user@a.example",
        "https://localhost",
        "https://127.0.0.1",
        "https://[::1]",
        "https://169.254.169.254",
        "https://a.example:0",
        "https://a.example:65536",
        "https://a.example:",
    ],
)
def test_bad_configuration_never_falls_back(
    monkeypatch: pytest.MonkeyPatch, bad: str
) -> None:
    monkeypatch.setenv("EVAL_FILE_ORIGIN", "https://valid.example")
    monkeypatch.setenv("EVAL_FILE_ORIGINS", bad)
    with pytest.raises(ValueError, match="configuration"):
        trusted_origins()


@pytest.mark.parametrize(
    "url",
    [
        "http://a.example/doc",
        "https://a.example.evil/doc",
        "https://other.cloudfront.net/doc",
        "https://a.example:444/doc",
        "https://user:pass@a.example/doc",
        "https://@a.example/doc",
        "https://a.example/doc#",
        "https://a.example/doc#part",
        "https://a.example/bad%ZZ",
        "https://a.example/a b",
        "https://a.example\\evil/doc",
        "https://a.example:bad/doc",
        "https://[::1/doc",
        "https://a.example:/doc",
    ],
)
def test_reject_invalid_document_url(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    monkeypatch.setenv("EVAL_FILE_ORIGINS", "https://a.example")
    with pytest.raises(ValueError):
        document_url(url, trusted_origins())


def test_fixture_is_explicit_and_exact(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EVAL_FILE_ORIGINS", "http://127.0.0.1:18761")
    monkeypatch.setenv("CLAIMIQ_FIXTURE", "0")
    with pytest.raises(ValueError):
        trusted_origins()
    monkeypatch.setenv("CLAIMIQ_FIXTURE", "1")
    assert document_url("http://127.0.0.1:18761/a", trusted_origins()).path == "/a"
    monkeypatch.setenv("EVAL_FILE_ORIGINS", "http://127.0.0.1:18762")
    with pytest.raises(ValueError):
        trusted_origins()
