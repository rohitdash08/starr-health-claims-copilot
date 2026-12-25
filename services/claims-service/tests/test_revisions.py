import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import psycopg
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb
from pydantic import ValidationError

from claims_service.assess import refresh_step
from claims_service.main import create_app
from claims_service.revisions import Edit, Refresh, enqueue


def test_validation() -> None:
    with pytest.raises(ValidationError):
        Refresh(token=uuid4(), jobs={uuid4(): 0}, reason="  ")
    for amount in ("0", "NaN", "-1", "1.001", "1e3"):
        with pytest.raises(ValidationError):
            Edit(field="total_billed", value=amount, line=0, page=1, ordinal=0)


@pytest.mark.skipif(
    not os.getenv("REVISION_TEST_PORT"), reason="isolated postgres required"
)
def test_lifecycle(monkeypatch: pytest.MonkeyPatch) -> None:
    for key, value in dict(
        PGHOST="127.0.0.1",
        PGPORT=os.environ["REVISION_TEST_PORT"],
        PGDATABASE="revision_test",
        PGUSER="postgres",
    ).items():
        monkeypatch.setenv(key, value)
    sql = Path("src/claims_service/intake.sql").read_text()
    a, b = uuid4(), uuid4()
    docs = {
        "pages": [
            {
                "ordinal": 0,
                "page": 1,
                "lines": [{}],
                "fields": [{"field": "patient_name", "value": "Ana", "line": 0}],
            }
        ]
    }
    result: dict[str, Any] = dict(
        decision="query",
        payable_amount=1.23,
        fields=dict(
            patient_name="Ana",
            admission_date=None,
            discharge_date=None,
            diagnosis=None,
            total_billed=2.34,
        ),
        fraud_flags=[],
    )
    with psycopg.connect(autocommit=True) as db:
        assert db.info.dbname == "revision_test"
        db.execute("CREATE SCHEMA IF NOT EXISTS app")
        if not db.execute(
            "SELECT 1 FROM pg_roles WHERE rolname='claims_app'"
        ).fetchone():
            db.execute("CREATE ROLE claims_app")
        db.execute(sql.split("-- Additive")[0])
        for job in (a, b):
            db.execute(
                """INSERT INTO app.eval_intake
            (job,claim_id,request,status,assessment,source)
            VALUES(%s,%s,%s,'ready',%s,'manual')""",
                (
                    job,
                    str(job),
                    Jsonb(dict(policy_number="fixture", network=True)),
                    Jsonb(dict(documents=docs, result=result)),
                ),
            )
        db.execute(sql)
        db.execute(sql)

        def run(req: Refresh) -> int:
            try:
                enqueue(req, "one")
                return 202
            except HTTPException as exc:
                return exc.status_code

        def request(**kwargs: Any) -> Refresh:
            return Refresh(token=uuid4(), reason="source checked", **kwargs)

        bulk = request(jobs={a: 0, b: 0})
        with ThreadPoolExecutor(2) as pool:
            assert sorted(pool.map(run, [bulk, request(jobs={a: 0, b: 0})])) == [
                202,
                409,
            ]
        token = db.execute(
            "SELECT token FROM app.reassessment WHERE job=%s", (a,)
        ).fetchone()
        assert token
        assert run(bulk.model_copy(update={"token": token[0]})) == 202

        def call(
            client: httpx.Client, name: str, path: str, body: dict[str, Any]
        ) -> dict[str, Any]:
            if name == "DOCUMENT":
                assert "?fresh=" in path
                return docs
            if name == "INTEGRATION":
                assert path == "/internal/lookup"
                return {"PolicyNumber": "fixture"}
            assert path == "/internal/assess"
            name = body["documents"]["pages"][0]["fields"][0]["value"]
            return {
                "result": {
                    **result,
                    "fields": {**result["fields"], "patient_name": name},
                }
            }

        monkeypatch.setattr("claims_service.assess.call", call)
        with httpx.Client() as client:
            assert refresh_step(client) and refresh_step(client)
            assert not refresh_step(client)
            correction = request(
                jobs={a: 1},
                edit=Edit(
                    field="patient_name", value="Anna", line=0, page=1, ordinal=0
                ),
            )
            assert run(correction) == 202
            assert run(request(jobs={a: 1})) == 409
            assert refresh_step(client)
            assert run(request(jobs={a: 2}, scope="full")) == 202
            assert refresh_step(client)

            def snapshot() -> Any:
                row = db.execute(
                    "SELECT assessment FROM app.eval_intake WHERE job=%s", (a,)
                ).fetchone()
                assert row
                return row[0]

            saved = snapshot()
            assert saved["documents"] == docs
            assert saved["result"]["fields"]["patient_name"] == "Anna"
            assert saved["result"]["payable_amount"] == 1.23
            db.execute(
                "UPDATE app.eval_intake SET reviewed_at=now() WHERE job=%s", (a,)
            )
            db.execute(
                """INSERT INTO app.claim_audit(job,actor,event,detail)
            VALUES(%s,'one','core','{"ref":"existing"}')""",
                (a,),
            )
            assert run(request(jobs={a: 3})) == 409
            authorized = request(jobs={a: 3}, finalized=True)
            assert run(authorized) == 403
            monkeypatch.setenv("CLAIMIQ_REASSESS_OPERATORS", "one")
            assert run(authorized) == 202

            def fail(*args: Any) -> None:
                raise ValueError

            monkeypatch.setattr("claims_service.assess.call", fail)
            for _ in range(3):
                db.execute(
                    "UPDATE app.reassessment SET lease_until=NULL WHERE job=%s", (a,)
                )
                assert refresh_step(client)
            assert snapshot() == saved
            assert db.execute(
                """SELECT state FROM app.reassessment
            WHERE job=%s AND revision=4""",
                (a,),
            ).fetchone() == ("failed",)
            assert db.execute(
                """SELECT detail->>'ref' FROM app.claim_audit
              WHERE job=%s AND event='core'""",
                (a,),
            ).fetchone() == ("existing",)
            assert db.execute(
                """SELECT prior->'result' FROM app.reassessment
              WHERE job=%s AND revision=2""",
                (a,),
            ).fetchone() == (result,)

            monkeypatch.setattr("claims_service.assess.call", call)
            assert run(request(jobs={a: 4}, finalized=True)) == 202

            def delayed(*args: Any) -> dict[str, Any]:
                db.execute(
                    """UPDATE app.reassessment SET lease_until=NULL
                    WHERE job=%s AND revision=5""",
                    (a,),
                )
                monkeypatch.setattr("claims_service.assess.call", call)
                assert refresh_step(client)
                return {"PolicyNumber": "fixture"}

            monkeypatch.setattr("claims_service.assess.call", delayed)
            assert refresh_step(client)
            assert db.execute(
                """SELECT count(*) FROM app.claim_audit
                WHERE job=%s AND event='refresh_ready'
                AND detail->>'revision'='5'""",
                (a,),
            ).fetchone() == (1,)
            assert db.execute(
                """SELECT detail->>'prior_value' FROM app.claim_audit
                WHERE job=%s AND event='correction'""",
                (a,),
            ).fetchone() == ("Ana",)
        monkeypatch.setenv("ENABLE_EVAL_API", "true")
        monkeypatch.setenv("EVAL_PUBLIC_BASE", "https://claims.example")
        monkeypatch.setenv("EVAL_FILE_ORIGIN", "https://files.example")
        monkeypatch.setenv("INTAKE_KEY", "x" * 40)
        monkeypatch.setenv("OFFICER_USERS", '{"one":"abcdefghijklmnop"}')
        with TestClient(create_app()) as api:
            body = dict(
                claim_id=str(uuid4()),
                policy_number="fixture",
                files=["https://files.example/doc"],
                network=True,
            )
            response = api.post("/api/eval/claims", json=body)
            assert response.status_code == 202
            url = response.json()["status_url"]
            assert api.get(url).json() == {"status": "queued"}
            db.execute(
                """UPDATE app.eval_intake SET assessment=%s,status='ready'
              WHERE claim_id=%s""",
                (Jsonb(dict(result=result)), body["claim_id"]),
            )
            assert api.get(url).json() == {"status": "ready", "result": result}
            api.auth = ("one", "abcdefghijklmnop")
            api.headers["X-ClaimIQ"] = "desk"
            assert api.get("/desk/queue").status_code == 200
            assert api.get(f"/desk/{a}").json()["history"][0]["revision"] == 5
            assert (
                api.post(
                    "/desk/reassess",
                    json=dict(
                        jobs={url.split("/")[-1]: 0},
                        token=str(uuid4()),
                        reason="ineligible",
                    ),
                ).status_code
                == 409
            )
            assert api.get(url).json() == {"status": "ready", "result": result}
            edit_request = dict(
                jobs={str(b): 1},
                token=str(uuid4()),
                reason="confirmed against ID",
                edit=dict(
                    field="patient_name", value="Anna", line=0, page=1, ordinal=0
                ),
            )
            api.auth = None
            assert api.post("/desk/reassess", json=edit_request).status_code == 401
            api.auth = ("one", "abcdefghijklmnop")
            db.execute("UPDATE app.eval_intake SET source='sample' WHERE job=%s", (b,))
            monkeypatch.delenv("CLAIMIQ_REASSESS_OPERATORS")
            assert api.post("/desk/reassess", json=edit_request).status_code == 403
            monkeypatch.setenv("CLAIMIQ_REASSESS_OPERATORS", "one")
            assert api.post("/desk/reassess", json=edit_request).status_code == 202
            assert api.post("/desk/reassess", json=edit_request).status_code == 202
            path = "/desk/reassess/" + str(edit_request["token"])
            assert api.get(path).json()[0]["state"] == "queued"
            with httpx.Client() as local:
                assert refresh_step(local)
            assert api.get(path).json()[0]["state"] == "ready"
            assert api.get(f"/desk/{a}").json()["reviewed_at"]
