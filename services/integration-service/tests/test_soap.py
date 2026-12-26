import asyncio
import time
import xml.etree.ElementTree as xml
from collections.abc import Callable
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi import HTTPException

from integration_service.main import create_app
from integration_service.routes import Decision, submit
from integration_service.soap import ENV, FIELDS, NS, Core, CoreError, envelope, parse


def reply(content: str, status: int = 200) -> httpx.Response:
    raw = f'<s:Envelope xmlns:s="{ENV[1:-1]}"><s:Body>{content}</s:Body></s:Envelope>'
    return httpx.Response(status, content=raw.encode())


def fault(code: str) -> httpx.Response:
    return reply(
        f"<s:Fault><detail><ErrorCode>{code}</ErrorCode></detail></s:Fault>", 500
    )


@pytest.fixture(autouse=True)
def configure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("STARR_SOAP_BASE_URL", raising=False)
    monkeypatch.setenv("STARR_SOAP_USERNAME", "example")
    monkeypatch.setenv("STARR_SOAP_PASSWORD", "password-test")
    monkeypatch.setenv("STARR_OFFICER_KEY", "officer")
    monkeypatch.setenv("INTAKE_KEY", "worker")
    monkeypatch.delenv("STARR_ENABLE_SUBMIT", raising=False)
    monkeypatch.setattr(time, "sleep", lambda _: None)


def test_escaped_payload() -> None:
    data = envelope("GetPolicy", {"PolicyNumber": "a&<>"})
    assert xml.fromstring(data).findtext(".//" + NS + "PolicyNumber") == "a&<>"


def test_session_renew_and_busy() -> None:
    actions: list[str] = []
    replies = [
        reply("<LoginResponse><SessionToken>A</SessionToken></LoginResponse>"),
        fault("SESSION_EXPIRED"),
        reply("<LoginResponse><SessionToken>B</SessionToken></LoginResponse>"),
        fault("SYSTEM_BUSY"),
        reply(
            "<GetPolicyResponse><Policy>"
            + "".join(f"<{field}>p</{field}>" for field in FIELDS)
            + "</Policy></GetPolicyResponse>"
        ),
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/core"
        actions.append(request.headers["SOAPAction"])
        return replies.pop(0)

    core = Core(httpx.MockTransport(handler))
    assert core.lookup("p")["PolicyNumber"] == "p"
    assert actions == ["Login", "GetPolicy", "Login", "GetPolicy", "GetPolicy"]


def test_call_count() -> None:
    core = Core(
        httpx.MockTransport(
            lambda _: reply(
                "<LoginResponse><SessionToken>T</SessionToken></LoginResponse>"
            )
        )
    )
    for _ in range(25):
        core.reserve()
    assert core.remaining == 0
    core.reserve()
    assert core.remaining == 24


@pytest.mark.parametrize("code", ["INVALID_REQUEST", "POLICY_NOT_FOUND", "SYSTEM_BUSY"])
def test_retry_limits(code: str) -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return fault(code)

    with pytest.raises(CoreError, match=code):
        Core(httpx.MockTransport(handler)).lookup("x")
    assert len(calls) == (3 if code == "SYSTEM_BUSY" else 1)


def test_no_blind_submit_retry() -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.headers["SOAPAction"] == "Login":
            return reply(
                "<LoginResponse><SessionToken>A</SessionToken></LoginResponse>"
            )
        raise httpx.ReadTimeout("delayed")

    with pytest.raises(CoreError, match="UNAVAILABLE"):
        Core(httpx.MockTransport(handler)).call(
            "SubmitClaimDecision", {"RequestId": "a"}
        )
    assert len(calls) == 2


def test_reconcile() -> None:
    status = reply(
        "<GetClaimStatusResponse><ReferenceNumber>ref</ReferenceNumber>"
        "<PayableAmount>12.0</PayableAmount><Status>OK</Status></GetClaimStatusResponse>"
    )
    core = Core(httpx.MockTransport(lambda _: status))
    core.token = "token"
    core.remaining = 2
    core.deadline = time.monotonic() + 10
    fields = {"ClaimId": "x", "PayableAmount": "12.00"}
    assert core.reconcile(fields, "ref")["Status"] == "OK"
    with pytest.raises(CoreError, match="RECONCILIATION_REQUIRED"):
        core.reconcile(fields, "other")


def test_unsafe_xml() -> None:
    with pytest.raises(CoreError):
        parse("Login", b'<!DOCTYPE a [<!ENTITY x "b">]><a>&x;</a>', 200)


def test_officer_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    data = {
        "claim_id": "fake",
        "decision": "approve",
        "source": "manual",
        "payable_amount": 10,
        "officer": "person",
        "approved": True,
        "remarks": "checked",
    }

    async def check() -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=create_app()), base_url="http://private"
        ) as client:
            route = "/internal/submit"
            assert (await client.post(route, json=data)).status_code == 404
            assert (
                await client.post(route, json=data, headers={"X-Intake-Key": "worker"})
            ).status_code == 404
            headers = {"X-Officer-Key": "officer"}
            assert (
                await client.post(route, json=data, headers=headers)
            ).status_code == 403
            monkeypatch.setenv("STARR_ENABLE_SUBMIT", "true")
            denied = await client.post(
                route, json={**data, "approved": False}, headers=headers
            )
            assert denied.status_code == 403
            invalid = await client.post(
                route, json={**data, "source": "eval"}, headers=headers
            )
            assert invalid.status_code == 422
            changes: list[dict[str, object]] = [
                {"decision": "query"},
                {"payable_amount": 0},
            ]
            for change in changes:
                denied = await client.post(
                    route, json={**data, **change}, headers=headers
                )
                assert denied.status_code == 422

    asyncio.run(check())


def test_submission_reuses_durable_request_id(monkeypatch: pytest.MonkeyPatch) -> None:
    """Simulate a crash after remote acceptance and before local persistence."""
    db = MagicMock()
    connection = MagicMock()
    connection.return_value.__enter__.return_value = db
    monkeypatch.setattr("integration_service.routes.psycopg.connect", connection)
    request = Decision.model_validate(
        {
            "claim_id": "example",
            "officer": "A",
            "remarks": "checked",
            "payable_amount": 10,
            "decision": "approve",
            "approved": True,
            "source": "manual",
        }
    )
    core = MagicMock(spec=Core)
    record: list[object] = []

    def execute(sql: str, params: tuple[object, ...]) -> MagicMock:
        cursor = MagicMock()
        if "pg_try_advisory_lock" in sql:
            cursor.fetchone.return_value = (True,)
        elif "INSERT INTO" in sql and not record:
            record.extend([params[1], params[2], None, 0])
        elif "SELECT request_id" in sql:
            cursor.fetchone.return_value = tuple(record)
        elif "attempts=attempts+1" in sql:
            record[3] = 1
        elif "SET reference" in sql:
            record[2] = params[0]
        return cursor

    db.execute.side_effect = execute
    replies = iter([CoreError("UNAVAILABLE"), {}, {"ReferenceNumber": "ref"}])

    def send(
        operation: str,
        fields: dict[str, str],
        *,
        before_send: Callable[[], None] | None = None,
    ) -> object:
        if before_send:
            before_send()
        result = next(replies)
        if isinstance(result, CoreError):
            raise result
        return result

    core.call.side_effect = send
    with pytest.raises(CoreError):
        submit(core, request)
    submit(core, request)
    submit(core, request)
    calls = core.call.call_args_list
    assert [c.args[0] for c in calls] == [
        "SubmitClaimDecision",
        "GetClaimStatus",
        "SubmitClaimDecision",
    ]
    assert calls[0].args[1]["RequestId"] == calls[2].args[1]["RequestId"]
    assert core.reconcile.call_count == 2
    with pytest.raises(HTTPException) as conflict:
        submit(core, request.model_copy(update={"remarks": "edited"}))
    assert conflict.value.status_code == 409


def test_login_timeout_and_expiry_during_write() -> None:
    actions: list[str] = []
    attempts = []
    responses = iter(
        [
            reply("<LoginResponse><SessionToken>A</SessionToken></LoginResponse>"),
            fault("SESSION_EXPIRED"),
            reply("<LoginResponse><SessionToken>B</SessionToken></LoginResponse>"),
            fault("SYSTEM_BUSY"),
            reply(
                "<SubmitClaimDecisionResponse><ReferenceNumber>R</ReferenceNumber></SubmitClaimDecisionResponse>"
            ),
        ]
    )

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/core"
        actions.append(request.headers["SOAPAction"])
        if len(actions) == 1:
            raise httpx.ConnectTimeout("offline")
        if actions[-1] == "SubmitClaimDecision":
            assert (
                xml.fromstring(request.content).findtext(".//" + NS + "RequestId")
                == "stable"
            )
        return next(responses)

    # Login failure consumes one retry. Verify exhaustion without a fourth attempt.
    core = Core(httpx.MockTransport(handle))
    with pytest.raises(CoreError, match="SYSTEM_BUSY"):
        core.call(
            "SubmitClaimDecision",
            {"RequestId": "stable"},
            before_send=lambda: attempts.append(1),
        )
    assert len(attempts) == 2
    assert actions == [
        "Login",
        "Login",
        "SubmitClaimDecision",
        "Login",
        "SubmitClaimDecision",
    ]


@pytest.mark.parametrize(
    "update",
    [
        {"Status": "PENDING"},
        {"Status": "FAILED"},
        {"ClaimId": "other"},
        {"Decision": "REJECT"},
        {"PayableAmount": "10.01"},
        {"PayableAmount": "NaN"},
    ],
)
def test_unresolved_status(update: dict[str, str]) -> None:
    core = Core()
    fields = {"ClaimId": "id", "Decision": "APPROVE", "PayableAmount": "10.00"}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            core,
            "call",
            lambda *_: {**fields, "ReferenceNumber": "R", "Status": "OK", **update},
        )
        with pytest.raises(CoreError, match="RECONCILIATION_REQUIRED"):
            core.reconcile(fields, "R")


@pytest.mark.parametrize("timeout", [True, False])
def test_lookup_diagnostic(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, timeout: bool
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/core"
        if timeout:
            raise httpx.ReadTimeout("private-trace")
        if request.headers["SOAPAction"] == "Login":
            return reply(
                "<LoginResponse><SessionToken>private-token</SessionToken></LoginResponse>"
            )
        assert (
            xml.fromstring(request.content).findtext(".//" + NS + "PolicyNumber")
            == "private-number"
        )
        return httpx.Response(403, text="private-fault")

    monkeypatch.setattr(
        "integration_service.routes.Core", lambda: Core(httpx.MockTransport(handler))
    )

    async def check() -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=create_app()), base_url="http://private"
        ) as client:
            result = await client.post(
                "/internal/lookup",
                json={"policy_number": "private-number"},
                headers={"X-Intake-Key": "worker"},
            )
            assert result.status_code == 503
            assert result.json()["detail"] == ("UNAVAILABLE" if timeout else "BAD_XML")

    asyncio.run(check())
    expected = (
        "operation=Login code=UNAVAILABLE http=0 transport=READ_TIMEOUT"
        if timeout
        else "operation=GetPolicy code=BAD_XML http=403 transport=NONE"
    )
    assert expected in caplog.text
    assert "private-" not in caplog.text and "password-test" not in caplog.text


@pytest.mark.parametrize("suffix", ["", "/", "/core", "/core/"])
@pytest.mark.parametrize(
    "operation", ["Login", "GetPolicy", "SubmitClaimDecision", "GetClaimStatus"]
)
def test_sandbox_wire_contract(
    monkeypatch: pytest.MonkeyPatch, suffix: str, operation: str
) -> None:
    host = "https://d1zpa9eaxy19y4.cloudfront.net"
    monkeypatch.setenv("STARR_SOAP_BASE_URL", host + suffix)
    fields = (
        {"Username": "fixture"} if operation == "Login" else {"SessionToken": "fixture"}
    )

    def inspect(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert str(request.url) == host + "/core"
        assert request.headers["SOAPAction"] == operation
        assert request.headers["Content-Type"] == "text/xml; charset=utf-8"
        root = xml.fromstring(request.content)
        assert root.tag == "{http://schemas.xmlsoap.org/soap/envelope/}Envelope"
        assert root[0].tag == ENV + "Body"
        node = root[0][0]
        assert node.tag == "{http://starrhealth.example/core/v1}" + operation
        assert {child.tag: child.text for child in node} == {
            NS + k: v for k, v in fields.items()
        }
        return reply(
            f'<c:{operation}Response xmlns:c="http://starrhealth.example/core/v1">'
            f"<c:Result>fixture</c:Result></c:{operation}Response>"
        )

    assert Core(httpx.MockTransport(inspect)).post(operation, fields) == {
        "Result": "fixture"
    }


def test_unapproved_endpoint_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STARR_SOAP_BASE_URL", "https://other.invalid/core")
    handler = MagicMock()
    with pytest.raises(CoreError, match="INVALID_SOAP_ENDPOINT"):
        Core(httpx.MockTransport(handler)).reserve()
    handler.assert_not_called()
