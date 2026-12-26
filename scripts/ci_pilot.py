"""Run via stdin in the isolated CI document container. No external API calls."""

import base64
import io
import os
import time
from uuid import uuid4

import httpx
from PIL import Image, ImageDraw, ImageFont

image = Image.new("RGB", (1200, 800), "white")
ImageDraw.Draw(image).multiline_text(
    (60, 60),
    "FINAL BILL\nBill No: DEMO/2026/123\nPatient: Sample User\n"
    "Particulars     Amount\nRoom rent   500.00\nTOTAL 500.00",
    font=ImageFont.load_default(size=45),
    fill="black",
    spacing=25,
)
buf = io.BytesIO()
image.save(buf, "PNG")
with httpx.Client(base_url="http://claims:8002", timeout=20, trust_env=False) as c:
    for url in ("http://claims:8002", "http://document:8003"):
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            try:
                if c.get(url + "/health/ready", timeout=3).status_code == 200:
                    break
            except httpx.TransportError:
                pass
            time.sleep(1)
        else:
            raise RuntimeError(f"Readiness timeout for {url}")
    assert c.get("/desk").status_code == 401
    c.auth = ("demo", os.environ["CI_OFFICER_PASSWORD"])
    c.headers["X-ClaimIQ"] = "desk"
    assert c.get("/").status_code == 200
    response = c.post(
        "/desk",
        json=dict(
            claim_id=str(uuid4()),
            policy_number="demo",
            network=True,
            files=[base64.b64encode(buf.getvalue()).decode()],
        ),
    )
    response.raise_for_status()
    path = "/desk/" + response.json()["job"]
    for _ in range(90):
        claim = c.get(path).json()
        if claim["status"] in ("ready", "failed"):
            break
        time.sleep(1)
    assert claim["status"] == "ready"
    result = claim["assessment"]["result"]
    assert result["decision"] == "query"
    assert "policy_unavailable" in claim["assessment"]["reasons"]
    assert result["fields"]["total_billed"] == 500
    assert c.get(path + "/0/1").content.startswith(b"\x89PNG")
    assert c.post(path+"/assignment",json={"action":"start","ownership":0,"revision":0}).status_code==200
    action = dict(ownership=1,decision="query", payable_amount=0, reason="Missing policy")
    assert c.post(path + "/review", json=action).status_code == 200
    assert c.post(path + "/review", json=action).status_code == 409
    assert c.post(path + "/submit").status_code == 403
print("Synthetic pilot smoke passed")
