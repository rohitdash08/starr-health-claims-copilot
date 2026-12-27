# Verification scope

[Capabilities and setup](../README.md) describe this checkout. [Architecture](../ARCHITECTURE.md) describes the pilot and its boundaries.
The owner reported a deployed Mumbai pilot with 60 imported synthetic claims and working semantic retrieval.
This is deployment evidence for that release only. It does not establish the current checkout’s runtime behavior, accuracy or throughput.

## M7 local verification

Local verification completed on 27 December 2026. See the [20-claim evaluation and 13 policy regressions](../README.md#policy-year-comparison). M7 remains unreleased. The policy effective date is 1 January 2027. Follow the [controlled rollout](../ARCHITECTURE.md#policy-year-rollout) and record the actual release date when confirmed.

## Isolated integration checks

Run the [foundation checks](../README.md#verification) first. Use disposable databases with no production connectivity.
The revision lifecycle fixture expects a fresh local PostgreSQL database named `revision_test`, a `postgres` login and a port supplied in the environment.
Configure authentication privately. The test creates schema objects and writes synthetic claims.

```powershell
$env:REVISION_TEST_PORT = Read-Host 'Disposable PostgreSQL port'
Push-Location services/claims-service
try {
    .\.venv\Scripts\python.exe -m pytest -q tests/test_revisions.py
} finally {
    Pop-Location
    Remove-Item Env:REVISION_TEST_PORT
}
```

Without the port the database lifecycle test skips. Document duplicate tests have a separate `M4_TEST_DSN` opt-in.
See [release checks](../.github/workflows/release-checks.yml) for isolation and fixture details.

## Running portal

With an authorized local stack, public sample access, the 60-claim synthetic pack and indexed Ollama models, run the following from the root.
This check exercises live local inference. Omit the model and search requirements only when explicitly checking a deterministic configuration.

```powershell
python scripts/verify_portal.py --url http://127.0.0.1:8080 --count 60 --require-model --require-search
```

Inspect the assistant mode separately. A deterministic answer is not evidence that model ranking succeeded.
Use two officer sessions to check competing acquisitions, stale handover and senior reassignment.
Check that failed replay retains the last good assessment and that private policy evidence is inaccessible in sample mode.
Verify backup restoration and certificate renewal separately. Keep settlement disabled during these checks.
See [evaluation verification](EVALUATION_CONTRACT.md#verification) for the external contract.
