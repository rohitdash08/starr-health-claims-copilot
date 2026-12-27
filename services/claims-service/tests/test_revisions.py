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
        claim_type="inpatient",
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
                    Jsonb(
                        dict(documents=docs, result=result, lookup_issue="unavailable")
                    ),
                ),
            )
        db.execute(sql)
        db.execute(sql)

        monkeypatch.setenv("CLAIMIQ_OFFICER_ROLES", '{"one":"senior"}')
        monkeypatch.setenv(
            "OFFICER_USERS", '{"one":"abcdefghijklmnop","two":"ponmlkjihgfedcba"}'
        )
        monkeypatch.setenv("ENABLE_EVAL_API", "false")
        headers = {"X-ClaimIQ": "desk"}
        auth = {"one": ("one", "abcdefghijklmnop"), "two": ("two", "ponmlkjihgfedcba")}
        with TestClient(create_app(), headers=headers) as desk:
            path = f"/desk/{a}/assignment"

            def take(actor: str) -> int:
                return int(
                    desk.post(
                        path,
                        auth=auth[actor],
                        json=dict(action="start", revision=0, ownership=0),
                    ).status_code
                )

            with ThreadPoolExecutor(2) as workers:
                results = list(workers.map(take, auth))
            assert sorted(results) == [200, 409]
            owner = list(auth)[results.index(200)]
            other = "two" if owner == "one" else "one"
            assert (
                desk.get("/desk/operations?team=true", auth=auth["two"]).status_code
                == 403
            )
            assert (
                desk.get("/desk/operations?team=true", auth=auth["one"]).status_code
                == 200
            )
            assert (
                desk.post(
                    path,
                    auth=auth["two"],
                    json=dict(
                        action="reassign",
                        revision=0,
                        ownership=1,
                        target=other,
                        reason="transfer",
                    ),
                ).status_code
                == 403
            )
            assert (
                desk.post(
                    f"/desk/{a}/review",
                    auth=auth[other],
                    json=dict(
                        decision="query", payable_amount=0, reason="check", ownership=1
                    ),
                ).status_code
                == 409
            )
            assert (
                desk.post(
                    f"/desk/{a}/assist",
                    auth=auth[other],
                    json=dict(question="check", officer=owner),
                ).status_code
                == 403
            )
            assert (
                desk.post(
                    f"/desk/{a}/assist",
                    auth=auth[owner],
                    json=dict(question="check", revision=3),
                ).status_code
                == 409
            )
            for version in (1, 2):
                assert (
                    desk.post(
                        path,
                        auth=auth[owner],
                        json=dict(
                            action="request",
                            revision=0,
                            ownership=version,
                            reason=f"document {version}",
                        ),
                    ).status_code
                    == 200
                )
            ids = db.execute(
                "SELECT id FROM app.claim_audit WHERE job=%s "
                "AND event='request' ORDER BY id",
                (a,),
            ).fetchall()
            for version, item in enumerate(ids, 3):
                assert (
                    desk.post(
                        path,
                        auth=auth[owner],
                        json=dict(
                            action="resolve",
                            revision=0,
                            ownership=version,
                            request_id=item[0],
                            reason="verified page",
                        ),
                    ).status_code
                    == 200
                )
                assert desk.get(f"/desk/{a}", auth=auth[owner]).json()[
                    "review_state"
                ] == ("awaiting evidence" if version == 3 else "under review")
            assert (
                desk.post(
                    path,
                    auth=auth[owner],
                    json=dict(
                        action="release", revision=0, ownership=1, reason="stale"
                    ),
                ).status_code
                == 409
            )
            if owner != "one":
                assert (
                    desk.post(
                        path,
                        auth=auth["one"],
                        json=dict(
                            action="reassign",
                            revision=0,
                            ownership=5,
                            target="one",
                            reason="senior review",
                        ),
                    ).status_code
                    == 200
                )
            assert (
                desk.post(
                    f"/desk/{b}/assignment",
                    auth=auth["one"],
                    json=dict(action="start", revision=0, ownership=0),
                ).status_code
                == 200
            )
        versions = {a: 5 if owner == "one" else 6, b: 1}

        def run(req: Refresh) -> int:
            try:
                enqueue(req, "one")
                return 202
            except HTTPException as exc:
                return exc.status_code

        def request(**kwargs: Any) -> Refresh:
            return Refresh(
                token=uuid4(), ownership=versions, reason="source checked", **kwargs
            )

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
                "terms_snapshot": {"plan": "fixture", "version": "v1"},
                "result": {
                    **result,
                    "fields": {**result["fields"], "patient_name": name},
                },
            }

        monkeypatch.setattr("claims_service.assess.call", call)
        with httpx.Client() as client:
            assert refresh_step(client) and refresh_step(client)
            assert not refresh_step(client)
            assert run(request(jobs={a: 1, b: 1}, network=False)) == 422
            correction = request(
                network=False,
                jobs={a: 1},
                edit=Edit(
                    field="patient_name", value="Anna", line=0, page=1, ordinal=0
                ),
            )
            assert run(correction) == 202
            stored = db.execute(
                "SELECT actor,payload,requested FROM app.reassessment "
                "WHERE job=%s AND revision=2",
                (a,),
            ).fetchone()
            assert stored and stored[0] == "one" and stored[2]
            assert stored[1]["request"]["network"] is False
            assert stored[1]["request"]["reason"] == "source checked"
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

            successful = snapshot()
            assert run(request(jobs={a: 5}, finalized=True)) == 202

            def rejected(
                client: httpx.Client, name: str, path: str, body: dict[str, Any]
            ) -> dict[str, Any]:
                if name == "INTEGRATION":
                    return {"PolicyNumber": "fixture"}
                assert path == "/internal/assess"
                httpx.Response(
                    409,
                    json={"detail": "Historical citation mismatch"},
                    request=httpx.Request("POST", "http://fixture/internal/assess"),
                ).raise_for_status()
                raise AssertionError

            monkeypatch.setattr("claims_service.assess.call", rejected)
            assert refresh_step(client)
            assert snapshot() == successful
            assert db.execute(
                "SELECT state,attempts FROM app.reassessment "
                "WHERE job=%s AND revision=6",
                (a,),
            ).fetchone() == ("failed", 1)
            monkeypatch.setattr("claims_service.assess.call", call)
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
                ownership={str(b): 1},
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


def test_evidence_manifest_and_corrections(monkeypatch: pytest.MonkeyPatch) -> None:
    from claims_service.assess import assess

    job = uuid4()
    original = {
        "ordinal": 0,
        "page": 1,
        "lines": [{}],
        "fields": [{"field": "patient_name", "line": 0, "value": "Ana"}],
    }
    result = {
        "decision": "query",
        "payable_amount": 1.23,
        "claim_type": "inpatient",
        "fraud_flags": ["duplicate_bill"],
        "fields": {
            "patient_name": "Anna",
            "admission_date": None,
            "discharge_date": None,
            "diagnosis": None,
            "total_billed": 2.34,
        },
    }
    prior: dict[str, Any] = {
        "documents": {"pages": [original]},
        "result": result,
        "lookup_issue": "unavailable",
    }
    payload = {
        "request": {"scope": "evidence", "token": str(uuid4())},
        "receipt": {"ordinals": [1], "category": "revised bill"},
        "batches": [str(uuid4())],
        "edits": {
            "0:1:0:patient_name": {
                "ordinal": 0,
                "page": 1,
                "field": "patient_name",
                "line": 0,
                "original": "Ana",
                "value": "Anna",
            }
        },
    }

    def call(
        client: httpx.Client, name: str, path: str, body: dict[str, Any]
    ) -> dict[str, Any]:
        if name == "DOCUMENT":
            assert body == {"batches": payload["batches"]}
            assert path == f"/internal/extract/{job}"
            return {"pages": [original, {"ordinal": 1, "page": 1, "fields": []}]}
        if name == "INTEGRATION":
            assert path == "/internal/lookup"
            return {"PolicyNumber": "fixture"}
        assert name == "ADJUDICATION"
        docs = body["documents"]
        assert docs["pages"][0]["fields"][0]["value"] == "Anna"
        assert docs["prior_flags"] == ["duplicate_bill"]
        assert "verify_replacement" in docs["issues"]
        return {"result": result}

    monkeypatch.setattr("claims_service.assess.call", call)
    with httpx.Client() as client:
        out = assess(
            client,
            job,
            {"policy_number": "fixture", "network": True},
            False,
            prior=prior,
            payload=payload,
        )
    assert len(out["documents"]["pages"]) == 2
    assert len(prior["documents"]["pages"]) == 1
    assert out["documents"]["pages"][0]["fields"][0]["value"] == "Ana"


def test_replacement_confirmation_required() -> None:
    from claims_service.revisions import Addition

    for target, confirmed in [(0, False), (None, True)]:
        request = Refresh(
            token=uuid4(),
            jobs={uuid4(): 0},
            reason="received",
            scope="evidence",
            addition=Addition(
                category="replacement invoice",
                replaces=target,
                confirmed=confirmed,
                names=["new.pdf"],
                files=["example"],
            ),
        )
        with pytest.raises(HTTPException) as error:
            enqueue(request, "one")
        assert error.value.status_code == 422


def test_replacement_excludes_original_before_financial_rules(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from claims_service.assess import assess

    job = uuid4()
    result = dict(
        decision="query",
        payable_amount=5.01,
        claim_type="inpatient",
        fraud_flags=["duplicate_bill"],
        fields=dict(
            patient_name=None,
            admission_date=None,
            discharge_date=None,
            diagnosis=None,
            total_billed=6.02,
        ),
    )
    prior = {
        "lookup_issue": "unavailable",
        "documents": {"pages": [{"ordinal": 0, "page": 1, "kind": "bill"}]},
        "result": result,
    }
    payload = {
        "request": {"scope": "evidence", "token": str(uuid4())},
        "batches": [str(uuid4())],
        "edits": {},
        "retired": [0],
        "receipt": {"ordinals": [1], "replaces": 0, "category": "replacement invoice"},
    }

    def call(
        client: httpx.Client, name: str, path: str, body: dict[str, Any]
    ) -> dict[str, Any]:
        if name == "DOCUMENT":
            assert body["retired"] == [0]
            return {"pages": [{"ordinal": 1, "page": 1, "kind": "bill"}]}
        if name == "INTEGRATION":
            assert path == "/internal/lookup"
            return {"PolicyNumber": "fixture"}
        assert name == "ADJUDICATION"
        docs = body["documents"]
        assert [p["ordinal"] for p in docs["pages"]] == [1]
        assert docs["prior_flags"] == ["duplicate_bill"]
        return {"result": result}

    monkeypatch.setattr("claims_service.assess.call", call)
    with httpx.Client() as client:
        out = assess(
            client,
            job,
            {"policy_number": "fixture", "network": True},
            False,
            prior=prior,
            payload=payload,
        )
    assert out["result"] == result


def test_missing_historical_policy_cannot_use_latest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from claims_service.assess import assess

    def lookup(
        client: httpx.Client, name: str, path: str, body: dict[str, Any]
    ) -> dict[str, str]:
        assert name == "INTEGRATION" and path == "/internal/lookup"
        return {"PolicyNumber": "fixture"}

    monkeypatch.setattr("claims_service.assess.call", lookup)
    with (
        httpx.Client() as client,
        pytest.raises(ValueError, match="Historical policy unavailable"),
    ):
        assess(
            client,
            uuid4(),
            {"policy_number": "fixture", "network": True},
            False,
            prior={"documents": {"pages": []}, "result": {"fraud_flags": []}},
            payload={"request": {"scope": "adjudication"}, "edits": {}},
        )


@pytest.mark.parametrize(
    ("code", "message", "retry"),
    [
        (409, "Historical citation mismatch", False),
        (409, "Policy version changed", False),
        (409, "Unexpected conflict", True),
        (422, "Invalid input", False),
        (503, "Unavailable", True),
    ],
)
def test_replay_failure_classification(code: int, message: str, retry: bool) -> None:
    from claims_service.assess import replay_failure

    req = httpx.Request("POST", "http://fixture/internal/assess")
    res = httpx.Response(code, json={"detail": message}, request=req)
    reason, retryable = replay_failure(
        httpx.HTTPStatusError("private", request=req, response=res)
    )
    assert retryable is retry
    assert "private" not in reason
    if retry:
        assert "Historical" not in reason
    elif code == 409:
        assert reason == message


def test_legacy_replay_forwards_exact_references(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from claims_service.assess import assess

    ref = dict(
        plan="SMART",
        source="original.pdf",
        version="old",
        clause="4.1",
        quote="Original wording",
    )
    prior = {
        "documents": {"pages": []},
        "result": {"fraud_flags": []},
        "citations": [ref],
    }

    def call(
        client: httpx.Client, name: str, path: str, body: dict[str, Any]
    ) -> dict[str, Any]:
        if name == "INTEGRATION":
            return {"PolicyNumber": "fixture", "Plan": "SMART"}
        assert name == "ADJUDICATION"
        assert body["historical_refs"] == [ref] and body["terms_snapshot"] is None
        raise ValueError("Policy version changed")

    monkeypatch.setattr("claims_service.assess.call", call)
    with (
        httpx.Client() as client,
        pytest.raises(ValueError, match="Policy version changed"),
    ):
        assess(
            client,
            uuid4(),
            {"policy_number": "fixture", "network": True},
            False,
            prior=prior,
            payload={"request": {"scope": "adjudication"}, "edits": {}},
        )
    assert prior["citations"] == [ref] and "officer_refresh" not in prior["documents"]
