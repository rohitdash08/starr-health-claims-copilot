"""Run inside the benchmark assessor. Read one synthetic policy number on stdin."""

import sys
import time

import httpx
from claims_service.assess import call, service


def probe(number: str) -> str:
    if not number:
        return "MISSING_NUMBER"
    with httpx.Client(timeout=httpx.Timeout(100, connect=4), trust_env=False) as client:
        for _ in range(30):
            try:
                if client.get(
                    service("INTEGRATION") + "/health/ready", timeout=2
                ).is_success:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(1)
        else:
            return "INTEGRATION_NOT_READY"
        try:
            result = call(
                client, "INTEGRATION", "/internal/lookup", {"policy_number": number}
            )
        except httpx.HTTPStatusError as exc:
            return f"LOOKUP_HTTP_{exc.response.status_code}"
        except httpx.HTTPError:
            return "INTEGRATION_TRANSPORT"
        except ValueError:
            return "INVALID_RESPONSE"
        return "OK" if result.get("PolicyNumber") == number else "POLICY_MISMATCH"


if __name__ == "__main__":
    print(probe(sys.stdin.buffer.read().decode("utf-8").strip()))
