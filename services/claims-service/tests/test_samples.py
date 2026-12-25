import asyncio
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi import FastAPI, HTTPException

from claims_service.samples import Sample, install_samples, save_sample


def claim() -> Sample:
    return Sample(claim_id="CLM001", policy_number="P", network=True, files=["AQ=="])


def test_sample_operator_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTAKE_KEY", "x" * 64)
    app = FastAPI()
    install_samples(app)

    async def probe() -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            assert (await client.get("/internal/samples")).status_code == 404
            assert (
                await client.post("/internal/samples", json=claim().model_dump())
            ).status_code == 404

    asyncio.run(probe())


def test_resume_and_conflict(monkeypatch: pytest.MonkeyPatch) -> None:
    sample = claim()
    connection = MagicMock()
    monkeypatch.setattr("claims_service.samples.psycopg.connect", connection)
    db = connection.return_value.__enter__.return_value
    call = MagicMock(return_value={"received": 1})
    monkeypatch.setattr("claims_service.samples.call", call)
    prior = (sample.metadata(), "ready", None, False)
    fetch = db.execute.return_value.fetchone
    fetch.side_effect = [("inserted",), None, prior, None, prior, None, prior]
    assert save_sample(sample) == "processing"
    assert call.call_args.args[3]["sample"] is True
    assert save_sample(sample) == "ready"
    sample.retry_failed = True
    assert save_sample(sample) == "ready"
    sample.files = ["Ag=="]
    with pytest.raises(HTTPException) as err:
        save_sample(sample)
    assert err.value.status_code == 409
    call.assert_called_once()
