#!/usr/bin/env sh

set -eu

echo "Starting ClaimIQ Redis verification."

# Use the password configured inside the container.
: "${REDIS_PASSWORD:?REDIS_PASSWORD is required}"

# Isolate verification keys from real application data.
prefix="claimiq:verification:$$"

cache_key="${prefix}:cache"
hash_key="${prefix}:progress"
lock_key="${prefix}:lock"
counter_key="${prefix}:counter"

passed=0

pass_check() {
    passed=$((passed + 1))
    echo "[PASS] $1"
}

fail_check() {
    echo "[FAIL] $1"
    exit 1
}

# Authenticated Redis command helper.
redis_command() {
    REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli --raw "$@"
}

# Remove only keys created by this verification.
cleanup() {
    redis_command DEL \
        "$cache_key" \
        "$hash_key" \
        "$lock_key" \
        "$counter_key" > /dev/null || true
}

trap cleanup EXIT

# 1. Verify unauthenticated access is rejected.
unauthorized=$(redis-cli --raw PING 2>&1 || true)

case "$unauthorized" in
    *NOAUTH*)
        pass_check "Unauthenticated access rejected"
        ;;
    *)
        fail_check "Redis allowed unauthenticated access or returned an unexpected error"
        ;;
esac

# 2. Verify authenticated connectivity.
result=$(redis_command PING)

if [ "$result" = "PONG" ]; then
    pass_check "Authenticated connection established"
else
    fail_check "Redis authentication failed"
fi

# 3. Verify cache write.
result=$(redis_command SET "$cache_key" "claimiq-test" EX 60)

if [ "$result" = "OK" ]; then
    pass_check "Cache write"
else
    fail_check "Cache write failed"
fi

# 4. Verify cache read.
result=$(redis_command GET "$cache_key")

if [ "$result" = "claimiq-test" ]; then
    pass_check "Cache read"
else
    fail_check "Cache read failed"
fi

# 5. Verify expiration configuration.
ttl=$(redis_command TTL "$cache_key")

if [ "$ttl" -gt 0 ] && [ "$ttl" -le 60 ]; then
    pass_check "Cache expiration configured"
else
    fail_check "Invalid expiration"
fi

# 6. Verify claim progress storage.
redis_command HSET "$hash_key" \
    status processing \
    percentage 40 \
    stage ocr > /dev/null

redis_command EXPIRE "$hash_key" 60 > /dev/null

result=$(redis_command HGET "$hash_key" stage)

if [ "$result" = "ocr" ]; then
    pass_check "Claim processing progress"
else
    fail_check "Claim progress verification failed"
fi

# 7. Verify lock acquisition.
result=$(redis_command SET "$lock_key" worker-1 NX EX 30)

if [ "$result" = "OK" ]; then
    pass_check "Distributed lock acquired"
else
    fail_check "Lock acquisition failed"
fi

# 8. Ensure a second worker cannot acquire the same lock.
result=$(redis_command SET "$lock_key" worker-2 NX EX 30)

if [ -z "$result" ]; then
    pass_check "Duplicate lock acquisition prevented"
else
    fail_check "Second worker acquired an existing lock"
fi

# 9. Verify original lock ownership.
result=$(redis_command GET "$lock_key")

if [ "$result" = "worker-1" ]; then
    pass_check "Original lock ownership preserved"
else
    fail_check "Lock ownership changed unexpectedly"
fi

# 10. Verify atomic counters.
redis_command INCR "$counter_key" > /dev/null

result=$(redis_command INCR "$counter_key")

redis_command EXPIRE "$counter_key" 60 > /dev/null

if [ "$result" = "2" ]; then
    pass_check "Atomic request counter"
else
    fail_check "Atomic counter verification failed"
fi

# 11. Verify memory policy.
result=$(redis_command CONFIG GET maxmemory-policy | tail -n 1)

if [ "$result" = "noeviction" ]; then
    pass_check "Memory eviction policy"
else
    fail_check "Unexpected eviction policy"
fi

# 12. Verify configured maximum memory.
result=$(redis_command CONFIG GET maxmemory | tail -n 1)

if [ "$result" = "134217728" ]; then
    pass_check "Redis memory limit"
else
    fail_check "Unexpected Redis memory limit"
fi

echo ""
echo "Redis verification completed."
echo "Passed: $passed"
echo "Failed: 0"