"""Ephemeral SOAP sessions shared by integration workers and the reconciler."""

import hashlib
import os
import secrets
import time
from collections.abc import Callable
from typing import Any

from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.retry import Retry

# Reserve and acquire the renewal lease in a single operation. Never log replies.
RESERVE = """
local remaining = tonumber(redis.call('HGET', KEYS[1], 'remaining') or '0')
if remaining > 0 and redis.call('PTTL', KEYS[1]) > 0 then
    redis.call('HINCRBY', KEYS[1], 'remaining', -1)
    return {'reserved', redis.call('HGET', KEYS[1], 'token')}
end
if redis.call('SET', KEYS[2], ARGV[1], 'NX', 'PX', 20000) then
    return {'renew'}
end
return {'wait'}
"""
PUBLISH = """
if redis.call('GET', KEYS[2]) ~= ARGV[1] then return 0 end
redis.call('HSET', KEYS[1], 'token', ARGV[2], 'remaining', 24)
redis.call('PEXPIRE', KEYS[1], ARGV[3])
redis.call('DEL', KEYS[2])
return 1
"""
RELEASE = """
if redis.call('GET', KEYS[1]) == ARGV[1] then return redis.call('DEL', KEYS[1]) end
return 0
"""
INVALIDATE = """
if redis.call('HGET', KEYS[1], 'token') == ARGV[1] then
    return redis.call('DEL', KEYS[1])
end
return 0
"""


class SessionUnavailable(Exception):
    """Fail closed when the shared call budget cannot be established."""


class Sessions:
    def __init__(self, client: Redis, user: str) -> None:
        self.client = client
        self.key = "claimiq:starr:{" + hashlib.sha256(user.encode()).hexdigest() + "}"
        self.lock = self.key + ":renew"

    def execute(self, script: str, count: int, *args: str | int) -> Any:
        try:
            return self.client.eval(script, count, *args)
        except RedisError:
            raise SessionUnavailable from None

    def reserve(self, login: Callable[[], tuple[str, int]]) -> str:
        owner = secrets.token_hex(16)
        deadline = time.monotonic() + 22
        while time.monotonic() < deadline:
            result = self.execute(RESERVE, 2, self.key, self.lock, owner)
            if result[0] == "reserved":
                return str(result[1])
            if result[0] == "renew":
                started = time.monotonic()
                try:
                    token, ttl = login()
                    ms = int((ttl - (time.monotonic() - started)) * 1000)
                    if ms <= 0 or not self.execute(
                        PUBLISH, 2, self.key, self.lock, owner, token, ms
                    ):
                        raise SessionUnavailable
                    return token
                except Exception:
                    self.execute(RELEASE, 1, self.lock, owner)
                    raise
            time.sleep(0.1)
        raise SessionUnavailable

    def invalidate(self, token: str) -> None:
        self.execute(INVALIDATE, 1, self.key, token)


def configured() -> Sessions | None:
    host = os.getenv("STARR_REDIS_HOST")
    if not host:
        return None
    client = Redis(
        host=host,
        password=os.getenv("REDIS_PASSWORD"),
        decode_responses=True,
        socket_timeout=2,
        socket_connect_timeout=2,
        retry=Retry(NoBackoff(), 0),
    )
    return Sessions(client, os.getenv("STARR_SOAP_USERNAME", ""))
