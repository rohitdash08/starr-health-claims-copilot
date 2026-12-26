import json
import os
from unittest.mock import MagicMock
from uuid import uuid4

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

from claims_service import assistant
from claims_service.main import create_app


def example() -> assistant.Record:
    return {
        "result": {
            "fields": {"total_billed": 100},
            "payable_amount": 90,
            "decision": "partial",
            "fraud_flags": [],
        },
        "documents": {
            "pages": [
                {
                    "kind": "bill",
                    "ordinal": 0,
                    "page": 2,
                    "fields": [{"field": "total_billed", "value": 100, "line": 0}],
                    "lines": [{"text": "Balance 100"}],
                }
            ]
        },
        "reasons": [],
        "citations": [
            {"plan": "TEST", "quote": "Copay applies", "clause": "6.1", "page": 1}
        ],
        "ledger": [
            {
                "label": "Medicines",
                "billed": 100,
                "payable": 90,
                "reason": "Copay applies",
                "ordinal": 0,
                "page": 2,
                "line": 0,
            }
        ],
    }


def test_answers_link_to_one_claim(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CLAIMIQ_OLLAMA_MODEL", raising=False)
    a = example()
    line = assistant.answer("Why this payable amount?", a)
    assert line.mode == "evidence"
    assert line.evidence[0].page == 2 and line.evidence[0].line == 0
    assert "90.00" in line.summary
    assert assistant.answer("Policy clauses", a).evidence[0].text == "Copay applies"
    assert assistant.answer("Balance", a).evidence[0].text == "Balance 100"
    assert not assistant.answer("Unrelated claim UUID", a).evidence
    assert "No review signals" in assistant.answer("What needs review?", a).summary
    a["result"]["fraud_flags"] = ["total_mismatch"]
    assert assistant.answer("review", a).evidence[0].text == "total billed: 100"


@pytest.mark.parametrize(
    "content,mode",
    [
        ('{"ids":[1]}', "local"),
        ('{"ids":[10]}', "fallback"),
        ("text", "fallback"),
        ('{"ids":[-1]}', "fallback"),
        ('{"ids":[0,0]}', "fallback"),
        ('{"ids":[0,1]}', "fallback"),
        ('{"ids":[0],"decision":"approve"}', "fallback"),
        ('{"ids":[true]}', "fallback"),
    ],
)
def test_cannot_invent_evidence(
    monkeypatch: pytest.MonkeyPatch, content: str, mode: str
) -> None:
    monkeypatch.setenv("CLAIMIQ_OLLAMA_MODEL", "local")
    mock = MagicMock(
        return_value=httpx.Response(
            200,
            request=httpx.Request("POST", "http://test"),
            json={"response": content},
        )
    )
    monkeypatch.setattr(httpx, "post", mock)
    a = assistant.answer("Policy payable", example())
    assert a.mode == mode and "partial" in a.summary
    assert a.evidence[0].source == ("TEST §6.1" if mode == "local" else "Bill line")
    assert mock.call_args.kwargs["timeout"].read == 90
    assert mock.call_args.kwargs["json"]["keep_alive"] == "15m"
    schema = mock.call_args.kwargs["json"]["format"]["properties"]["ids"]
    assert schema["maxItems"] == 1
    assert schema["items"]["enum"] == [0, 1]
    assert mock.call_args.args[0] == "http://ollama:11434/api/generate"


def test_assistant_auth_and_scope(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CLAIMIQ_POLICY_SEARCH", raising=False)
    monkeypatch.setenv("OFFICER_USERS", json.dumps({"officer1": "x" * 20}))
    monkeypatch.setenv("ENABLE_EVAL_API", "false")
    monkeypatch.delenv("CLAIMIQ_OLLAMA_MODEL", raising=False)
    db = MagicMock()
    connect = MagicMock()
    connect.return_value.__enter__.return_value = db
    monkeypatch.setattr(psycopg, "connect", connect)
    job = uuid4()
    path = f"/desk/{job}/assist"
    body = {"question": "What is payable?"}
    with TestClient(create_app()) as client:
        assert client.post(path, json=body).status_code == 401
        client.auth = ("officer1", "x" * 20)
        assert client.post(path, json=body).status_code == 403
        client.headers["X-ClaimIQ"] = "desk"
        for bad in [
            {"question": " "},
            {"question": "X" * 301},
            {**body, "job": "other"},
        ]:
            assert client.post(path, json=bad).status_code == 422
        assert not db.execute.called
        db.execute.return_value.fetchone.return_value = None
        assert client.post(path, json=body).status_code == 404
        db.execute.return_value.fetchone.side_effect = [(example(), 0), (0,)]
        reply = client.post(path, json=body)
        assert reply.status_code == 200 and reply.headers["cache-control"] == "no-store"
        assert db.execute.call_args.args[1] == (job, True)
        assert db.execute.call_args.args[0].startswith("SELECT")


@pytest.mark.skipif(
    os.getenv("CLAIMIQ_ASSISTANT_LIVE") != "1", reason="Requires local Ollama"
)
def test_live_ranking() -> None:
    assert assistant.answer("Which policy clauses apply?", example()).mode == "local"


def test_public_assistant_query_is_sample_only(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi import FastAPI

    app = FastAPI()
    assistant.mount_assistant(app, lambda: "sample-viewer")
    db = MagicMock()
    connect = MagicMock()
    connect.return_value.__enter__.return_value = db
    monkeypatch.setattr(psycopg, "connect", connect)
    db.execute.return_value.fetchone.return_value = None
    job = uuid4()
    with TestClient(app) as client:
        result = client.post(
            f"/desk/{job}/assist", json={"question": "Which clauses apply?"}
        )
    assert result.status_code == 404
    sql, params = db.execute.call_args.args
    assert "source='sample' OR %s" in sql
    assert params == (job, False)


def test_retrieved_context_never_changes_decision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CLAIMIQ_POLICY_SEARCH", "true")
    monkeypatch.setenv("INTAKE_KEY", "secret")
    monkeypatch.delenv("CLAIMIQ_OLLAMA_MODEL", raising=False)
    a = example()
    ref = a["citations"][0]
    ref.update(source="plan.pdf", version="v1")
    post = MagicMock()
    post.return_value.json.return_value = [{**ref, "plan": "WRONG"}, ref]
    monkeypatch.setattr(httpx, "post", post)
    answer = assistant.answer("Policy exclusions", a)
    assert answer.semantic and "partial" in answer.summary
    assert "WRONG" not in str(answer.evidence)
    assert set(post.call_args.kwargs["json"]) == {"plan", "version", "question"}


def test_queue_saturation_isolation_and_recovery(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio
    import threading
    import time

    async def run() -> None:
        q = assistant.AssistantQueue()
        q.limit = 1
        started = asyncio.Event()
        release = threading.Event()
        loop = asyncio.get_running_loop()
        calls: list[assistant.Key] = []

        def generate(
            key: assistant.Key,
            a: assistant.Record,
            base: assistant.Answer,
            timing: assistant.Timing,
        ) -> assistant.Answer:
            calls.append(key)
            loop.call_soon_threadsafe(started.set)
            assert release.wait(5)
            return base.model_copy(update={"mode": "local"})

        monkeypatch.setattr(q, "generate", generate)
        job = uuid4()
        key: assistant.Key = ("one", job, 1, "payable")
        base = assistant.answer("payable", example(), offline=True)

        def send(k: assistant.Key) -> asyncio.Task[assistant.Answer]:
            return asyncio.create_task(q.submit(k, example(), base, time.monotonic()))

        first = send(key)
        await asyncio.wait_for(started.wait(), 2)
        same = send(key)
        other = send(("two", job, 1, "payable"))
        await asyncio.sleep(0)
        for distinct in [
            ("one", uuid4(), 1, "payable"),
            ("one", job, 2, "payable"),
            ("one", job, 1, "policy"),
        ]:
            busy = await send(distinct)
            assert busy.diagnostic == "saturated" and busy.evidence == base.evidence
        assert calls == [key]
        release.set()
        assert all(a.mode == "local" for a in await asyncio.gather(first, same, other))
        assert len(calls) == 2
        assert (await send(key)).mode == "local"
        assert len(calls) == 3
        q.pool.shutdown()

    asyncio.run(run())


def test_queue_timeout_and_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio
    import time

    async def run() -> None:
        q = assistant.AssistantQueue()
        q.wait = 0.02
        key: assistant.Key = ("one", uuid4(), 1, "payable")
        base = assistant.answer("payable", example(), offline=True)
        async with q.lock:
            result = await q.submit(key, example(), base, time.monotonic())
            assert result.diagnostic == "queue_timeout"
            expired = await q.submit(
                key, example(), base, time.monotonic() - q.deadline
            )
            assert expired.diagnostic == "deadline"
        await asyncio.gather(*q.pending.values())
        q.pool.shutdown()

    asyncio.run(run())


def test_changed_revision_rejected_after_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi import FastAPI

    app = FastAPI()
    assistant.mount_assistant(app, lambda: "one")
    monkeypatch.setattr(assistant, "load", lambda *args: (example(), 4))
    monkeypatch.setattr(assistant, "current_revision", lambda *args: 5)

    async def local(
        self: object,
        key: assistant.Key,
        assessment: assistant.Record,
        base: assistant.Answer,
        start: float,
    ) -> assistant.Answer:
        return base

    monkeypatch.setattr(assistant.AssistantQueue, "submit", local)
    with TestClient(app) as client:
        path = f"/desk/{uuid4()}/assist"
        for revision in (3, 4):
            reply = client.post(
                path, json={"revision": revision, "question": "payable"}
            )
            assert reply.status_code == 409


def test_timeout_does_not_log_evidence(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("CLAIMIQ_OLLAMA_MODEL", "fixture")
    monkeypatch.setattr(
        httpx, "post", MagicMock(side_effect=httpx.ReadTimeout("private"))
    )
    facts = [assistant.Evidence(source="private", text="private")]
    assert assistant.rank("private", facts) == (facts, "fallback")
    assert "timeout" in caplog.text and "private" not in caplog.text
