from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import fakeredis
import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from integration_service.sessions import PUBLISH, Sessions
from integration_service.soap import Core, CoreError


def test_shared_budget_and_expiration() -> None:
    server = fakeredis.FakeServer()
    clients = [
        fakeredis.FakeRedis(server=server, decode_responses=True) for _ in range(4)
    ]
    stores = [Sessions(c, "user") for c in clients]
    login = Mock(side_effect=[("one", 270), ("two", 270), ("three", 270)])
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda i: stores[i % 4].reserve(login), range(26)))
    assert results.count("one") == 25 and results.count("two") == 1
    assert login.call_count == 2
    store = stores[0]
    assert (
        0
        < int(store.execute("return redis.call('PTTL', KEYS[1])", 1, store.key))
        <= 270000
    )
    store.invalidate("one")
    assert store.reserve(login) == "two"
    clients[0].pexpire(store.key, 0)
    assert store.reserve(login) == "three"
    assert not store.execute(PUBLISH, 2, store.key, store.lock, "stale", "old", 270000)
    assert store.reserve(login) == "three"


def test_shared_expired_recovery_and_short_ttl(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STARR_SOAP_USERNAME", "fixture")
    monkeypatch.setenv("STARR_SOAP_PASSWORD", "fixture")
    monkeypatch.setattr("integration_service.soap.time.sleep", lambda _: None)
    client = fakeredis.FakeRedis(decode_responses=True)
    core = Core()
    core.shared = Sessions(client, "fixture")
    post = Mock(
        side_effect=[
            {"SessionToken": "one"},
            CoreError("SESSION_EXPIRED"),
            {"SessionToken": "two", "ExpiresInSeconds": "60"},
            {"ok": "yes"},
        ]
    )
    monkeypatch.setattr(core, "post", post)
    assert core.call("GetPolicy", {}) == {"ok": "yes"}
    assert post.call_count == 4
    assert (
        0
        < int(
            core.shared.execute(
                "return redis.call('PTTL', KEYS[1])", 1, core.shared.key
            )
        )
        <= 50000
    )


def test_redis_outage_does_not_create_local_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = Mock()
    client.eval.side_effect = RedisConnectionError("private")
    core = Core()
    core.shared = Sessions(client, "fixture")
    post = Mock()
    monkeypatch.setattr(core, "post", post)
    with pytest.raises(CoreError, match="^SESSION_STORE_UNAVAILABLE$"):
        core.reserve()
    post.assert_not_called()
