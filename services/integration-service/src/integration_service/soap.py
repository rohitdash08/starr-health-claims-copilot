"""Starr SOAP 1.1 transport. Never log XML, raw faults, tokens or member data."""

import os
import random
import socket
import ssl
import threading
import time
import xml.etree.ElementTree as xml
from collections.abc import Callable
from decimal import Decimal, InvalidOperation

import httpx
from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

from .sessions import SessionUnavailable, configured

SANDBOX = "https://d1zpa9eaxy19y4.cloudfront.net"
ENDPOINT = SANDBOX + "/core"
ENV = "{http://schemas.xmlsoap.org/soap/envelope/}"
NS = "{http://starrhealth.example/core/v1}"
RETRYABLE = {"SESSION_EXPIRED", "SYSTEM_BUSY", "UNAVAILABLE"}
FIELDS = {
    "PolicyNumber",
    "Plan",
    "MemberName",
    "Age",
    "Gender",
    "DateOfBirth",
    "SumInsured",
    "FirstPolicyStartDate",
}


class CoreError(Exception):
    """Only fixed diagnostic codes may cross this boundary."""

    operation = "Login"
    status = 0
    transport = "NONE"


def soap_endpoint() -> str:
    """Accept the sandbox base or operation URL only on the approved host."""
    base = os.getenv("STARR_SOAP_BASE_URL", "").strip().rstrip("/")
    if base not in {"", SANDBOX, ENDPOINT}:
        raise CoreError("INVALID_SOAP_ENDPOINT")
    return ENDPOINT


def transport_reason(error: httpx.HTTPError) -> str:
    cause: BaseException | None = error
    while cause is not None:
        if isinstance(cause, ssl.SSLError):
            return "TLS_ERROR"
        if isinstance(cause, socket.gaierror):
            return "DNS_ERROR"
        cause = cause.__cause__
    if isinstance(error, httpx.ConnectTimeout):
        return "CONNECT_TIMEOUT"
    if isinstance(error, httpx.ReadTimeout):
        return "READ_TIMEOUT"
    if isinstance(error, httpx.ConnectError):
        return "CONNECT_ERROR"
    return "HTTP_TRANSPORT"


def envelope(operation: str, fields: dict[str, str]) -> bytes:
    root = xml.Element(ENV + "Envelope")
    node = xml.SubElement(xml.SubElement(root, ENV + "Body"), NS + operation)
    for name, value in fields.items():
        xml.SubElement(node, NS + name).text = value
    return bytes(xml.tostring(root, encoding="utf-8", xml_declaration=True))


def parse(operation: str, raw: bytes, status: int) -> dict[str, str]:
    transient = status in {429, 502, 503, 504}
    try:
        root = ElementTree.fromstring(raw, forbid_dtd=True)
    except (xml.ParseError, DefusedXmlException, ValueError, LookupError):
        raise CoreError("UNAVAILABLE" if transient else "BAD_XML") from None
    body = root.find(ENV + "Body")
    if root.tag != ENV + "Envelope" or body is None or len(body) != 1:
        raise CoreError("INVALID_RESPONSE")
    node = body[0]
    if node.tag == ENV + "Fault":
        code = node.findtext(".//{*}ErrorCode", "").strip()
        if code in {
            "SESSION_EXPIRED",
            "POLICY_NOT_FOUND",
            "INVALID_REQUEST",
            "SYSTEM_BUSY",
        }:
            raise CoreError(code)
        raise CoreError("UNKNOWN_FAULT")
    if transient:
        raise CoreError("UNAVAILABLE")
    if status != 200 or node.tag.rsplit("}", 1)[-1] != operation + "Response":
        raise CoreError("INVALID_RESPONSE")
    result: dict[str, str] = {}
    for field in node.iter():
        if len(field) == 0 and field.text:
            key = field.tag.rsplit("}", 1)[-1]
            if key in result:
                raise CoreError("AMBIGUOUS_RESPONSE")
            result[key] = field.text.strip()
    return result


class Core:
    def __init__(self, transport: httpx.BaseTransport | None = None) -> None:
        self.transport = transport
        self.shared = configured()
        self.lock = threading.Lock()
        self.token = ""
        self.deadline = 0.0
        self.remaining = 0

    def post(self, operation: str, fields: dict[str, str]) -> dict[str, str]:
        status = 0
        try:
            with (
                httpx.Client(
                    transport=self.transport,
                    timeout=httpx.Timeout(10, connect=3),
                    trust_env=False,
                    follow_redirects=False,
                ) as client,
                client.stream(
                    "POST",
                    soap_endpoint(),
                    content=envelope(operation, fields),
                    headers={
                        "Content-Type": "text/xml; charset=utf-8",
                        "SOAPAction": operation,
                    },
                ) as response,
            ):
                status = response.status_code
                content = bytearray()
                for part in response.iter_bytes():
                    content.extend(part)
                    if len(content) > 256 * 1024:
                        raise CoreError("OVERSIZE_RESPONSE")
                return parse(operation, bytes(content), response.status_code)
        except CoreError as exc:
            exc.operation = operation
            exc.status = status
            raise
        except httpx.HTTPError as cause:
            error = CoreError("UNAVAILABLE")
            error.operation = operation
            error.status = status
            error.transport = transport_reason(cause)
            raise error from None

    def login(self) -> tuple[str, int]:
        user = os.getenv("STARR_SOAP_USERNAME")
        password = os.getenv("STARR_SOAP_PASSWORD")
        if not user or not password:
            raise CoreError("UNCONFIGURED")
        login = self.post("Login", {"Username": user, "Password": password})
        token = login.get("SessionToken")
        ttl = login.get("ExpiresInSeconds", "300")
        if (
            not token
            or not ttl.isascii()
            or not ttl.isdigit()
            or len(ttl) > 6
            or int(ttl) <= 10
        ):
            error = CoreError("INVALID_LOGIN")
            error.status = 200
            raise error
        return token, min(270, int(ttl) - 10)

    def reserve(self) -> str:
        if self.shared:
            try:
                return self.shared.reserve(self.login)
            except SessionUnavailable:
                raise CoreError("SESSION_STORE_UNAVAILABLE") from None
        with self.lock:
            if self.remaining <= 0 or time.monotonic() >= self.deadline:
                started = time.monotonic()
                self.token, ttl = self.login()
                self.deadline = started + ttl
                if self.deadline <= time.monotonic():
                    raise CoreError("INVALID_LOGIN")
                self.remaining = 25
            self.remaining -= 1
            return self.token

    def call(
        self,
        operation: str,
        fields: dict[str, str],
        *,
        before_send: Callable[[], None] | None = None,
    ) -> dict[str, str]:
        for attempt in range(3):
            token = ""
            try:
                token = self.reserve()
                if before_send is not None:
                    before_send()
                return self.post(operation, {"SessionToken": token, **fields})
            except CoreError as exc:
                code = str(exc)
                if code == "SESSION_EXPIRED" and token:
                    if self.shared:
                        try:
                            self.shared.invalidate(token)
                        except SessionUnavailable:
                            raise CoreError("SESSION_STORE_UNAVAILABLE") from None
                    else:
                        with self.lock:
                            if token == self.token:
                                self.remaining = 0
                if code not in RETRYABLE or attempt == 2:
                    raise
                if (
                    operation == "SubmitClaimDecision"
                    and token
                    and code == "UNAVAILABLE"
                ):
                    # Never replay a write until status has been investigated.
                    raise
                time.sleep(0.2 * (2**attempt) + random.uniform(0, 0.1))
        raise CoreError("UNAVAILABLE")

    def lookup(self, number: str) -> dict[str, str]:
        result = self.call("GetPolicy", {"PolicyNumber": number})
        if result.get("PolicyNumber") != number or not all(
            result.get(f) for f in FIELDS
        ):
            error = CoreError("INVALID_POLICY")
            error.operation = "GetPolicy"
            error.status = 200
            raise error
        return {key: result[key] for key in FIELDS}

    def reconcile(self, fields: dict[str, str], reference: str) -> dict[str, str]:
        status = self.call("GetClaimStatus", {"ClaimId": fields["ClaimId"]})
        try:
            amount = Decimal(status["PayableAmount"])
        except (KeyError, InvalidOperation, ValueError):
            raise CoreError("INVALID_STATUS") from None
        if (
            not reference
            or status.get("ReferenceNumber") != reference
            or not status.get("Status")
            or status["Status"].upper()
            in {"PENDING", "PROCESSING", "FAILED", "ERROR", "NOT_FOUND", "UNKNOWN"}
            or status.get("ClaimId", fields["ClaimId"]) != fields["ClaimId"]
            or (
                "Decision" in status
                and status["Decision"].upper() != fields.get("Decision")
            )
            or not amount.is_finite()
            or amount != Decimal(fields["PayableAmount"])
        ):
            raise CoreError("RECONCILIATION_REQUIRED")
        return {"ReferenceNumber": reference, "Status": status["Status"]}
