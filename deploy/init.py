"""One-time configuration on a clean host. No secrets in argv or stdout."""

import getpass
import ipaddress
import json
import os
import re
import secrets
import sys
from pathlib import Path


def generate(ip, origin, user, password):
    addr = ipaddress.IPv4Address(ip)
    if not addr.is_global or not re.fullmatch(r"https://[A-Za-z0-9.-]+", origin):
        raise ValueError("Expected a public IPv4 and HTTPS origin without path")
    if any(not v or any(c in v for c in "'\\\n\r") for v in (user, password)):
        raise ValueError("Invalid credential format")
    config = {
        "POSTGRES_USER": "claimiq_root",
        "POSTGRES_DB": "postgres",
        "RABBITMQ_DEFAULT_USER": "claimiq_admin",
        "RABBITMQ_DEFAULT_VHOST": "claimiq",
        "STARR_SOAP_USERNAME": user,
        "STARR_SOAP_PASSWORD": password,
        "EVAL_PUBLIC_BASE": "https://" + ip,
        "EVAL_FILE_ORIGIN": origin,
        "ENABLE_EVAL_API": "false",
        "STARR_ENABLE_SUBMIT": "false",
        "OFFICER_USERS": json.dumps(
            {f"officer{i}": secrets.token_hex(24) for i in range(1, 6)}
        ),
    }
    for k in (
        "POSTGRES_PASSWORD",
        "REDIS_PASSWORD",
        "RABBITMQ_DEFAULT_PASS",
        "INTAKE_KEY",
        "STARR_OFFICER_KEY",
    ):
        config[k] = secrets.token_hex(32)
    for svc in (
        "IDENTITY",
        "CLAIMS",
        "DOCUMENTS",
        "POLICY",
        "ADJUDICATION",
        "INTEGRATION",
    ):
        for role in ("APP", "MIGRATOR"):
            config[f"{svc}_DB_{role}_PASSWORD"] = secrets.token_hex(32)
    return "".join(f"{k}='{v}'\n" for k, v in config.items())


if __name__ == "__main__":
    dest = Path("/etc/claimiq/pilot.env")
    os.umask(0o077)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        sys.exit("Existing configuration preserved")
    value = generate(
        sys.argv[1],
        sys.argv[2],
        input("Sandbox username: "),
        getpass.getpass("Sandbox password: "),
    )
    with dest.open("x") as out:
        out.write(value)
