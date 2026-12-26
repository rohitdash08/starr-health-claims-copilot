# ClaimIQ — Health Claims Copilot

Claims officers need to reconcile hospital bills, discharge records and policy terms before deciding what to pay.
ClaimIQ connects each recommendation to the underlying documents, financial ledger and review history.
Officers can correct extraction errors, request evidence and record a decision. Submission to the insurer is a separate operation.

[Live demonstration](https://13.207.110.100/) · [Architecture and pilot design](ARCHITECTURE.md) · [Evaluation contract](docs/EVALUATION_CONTRACT.md)

## Five-minute walkthrough

1. Choose **Explore sample claims**. Open a synthetic case from the queue.
2. Select an extracted field or bill line. Compare the value with its highlighted source and OCR transcript.
3. Expand the deduction breakdown. Follow **Policy** to the cited clauses and compare billed and payable amounts.
4. On a query, inspect the checks and conflicting evidence. A verification request can exist without a fraud flag.
5. Use **Ask ClaimIQ** to ask “Why this payable amount?” and follow a source back to the relevant page.
6. With an authorized officer account, start review on an eligible manual claim and inspect **Manage review**, **History** and **Record decision**. Saving a review is consequential. Leave submission disabled during demonstrations.

The public viewer needs no login when enabled. It can explore imported samples and ask read-only questions.
It cannot acquire claims, change evidence, read private officer history, open private policy PDFs or submit decisions.
The live deployment may run an earlier release than this checkout.

## Test logins

Live application: https://13.207.110.100/

Select **Officer sign in** to access the officer workbench.

| Username | Password | Role |
|---|---|---|
| officer1 | SeniorClaim-IQ!1 | Senior Claims Officer |
| officer2 | SeniorClaim-IQ!2 | Senior Claims Officer |
| officer3 | JuniorClaim-IQ!3 | Claims Officer |
| officer4 | JuniorClaim-IQ!4 | Claims Officer |
| officer5 | JuniorClaim-IQ!5 | Claims Officer |

Settlement submission is disabled.

## Capability status

| Capability | Status | Boundary |
| --- | --- | --- |
| Intake, OCR and structured extraction | Implemented | PDF, PNG and JPEG. Page and line provenance where available. |
| Policy lookup and adjudication | Implemented | Sandbox membership lookup and three configured plans. |
| Financial reconciliation | Implemented | Decimal calculation, exclusions, room limits, shared caps and co-pay. |
| Fraud and clarification | Implemented | Four evaluation flags and independent verification holds. Signals require review. |
| Officer decisions and ownership | Implemented | Versioned assignment, escalation, senior reassignment and audited overrides. |
| Additional evidence and reassessment | Implemented | Retained documents, corrections, invoice replacement and prior revisions. Unverifiable policy history blocks replay. |
| Processing history and performance | Partial | Persisted stages, workload, turnaround and configurable SLA. Older timestamps can be absent. |
| Claim assistant | Implemented | Claim-scoped evidence search with optional local ranking and fallback. |
| Original policy evidence | Partial | Private archive required. Highlighting depends on verified PDF text positions. |
| SOAP and settlement | Implemented, gated | Lookup, explicit manual submission and status reconciliation. Submission defaults off. |
| External evaluation API | Implemented, disabled by default | Public reachability and end-to-end acceptance require separate verification. |
| M7 | Planned | Outside this release. |

## Technology

React 19, TypeScript and Vite build the portal. Nginx serves it and proxies same-origin requests.
Six Python 3.12 FastAPI packages separate domain responsibilities. Tesseract reads document images.
PostgreSQL 17 stores evidence and decisions. RabbitMQ transports evaluation intake and Redis coordinates SOAP sessions.
LangGraph coordinates review steps. Optional Ollama inference and pgvector retrieval support explanations and search.
The separate Bedrock overlays are experimental and unnecessary for this setup.

## Local setup

Use PowerShell 7.4+ on Windows, Python 3.12 on PATH, uv and Docker Engine with Linux containers and Compose v2 (`docker compose`).
Use Node.js 24 and npm for host-side frontend work. Chrome is needed for the browser fixture.
Run from a clean checkout with registry access. No sibling repository is required for this path.

### Configuration and test logins

Create a private local configuration once. This generates independent secrets and five local test logins without printing them.
The command refuses to overwrite an existing file.

```powershell
$env:UV_CACHE_DIR = Join-Path $PWD '.uv-cache'
@'
import json, secrets
from pathlib import Path
users = {f"officer{i}": secrets.token_hex(16) for i in range(1, 6)}
with open(".env", "x", encoding="utf-8") as out:
    for line in Path(".env.example").read_text(encoding="utf-8").splitlines():
        key, _, value = line.partition("=")
        if not value and (key.endswith("_PASSWORD") and key != "STARR_SOAP_PASSWORD"
                          or key in {"RABBITMQ_DEFAULT_PASS", "INTAKE_KEY", "STARR_OFFICER_KEY"}):
            line = key + "=" + secrets.token_hex(32)
        if key == "OFFICER_USERS":
            line = key + "='" + json.dumps(users) + "'"
        print(line, file=out)
'@ | python -
```

- In a private editor, supply organizer-issued `STARR_SOAP_USERNAME` and `STARR_SOAP_PASSWORD`. The integration client defaults to the approved sandbox. Without lookup, policy-dependent decisions cannot be verified.
- For the local walkthrough set `CLAIMIQ_SAMPLE_VIEWER=true` and `CLAIMIQ_OLLAMA_MODEL=qwen2.5:1.5b`. Keep `STARR_ENABLE_SUBMIT=false` and `ENABLE_EVAL_API=false`.
- Sign in with a generated ID and its password from the private `OFFICER_USERS` map. `officer1` and `officer2` have senior authority through `CLAIMIQ_OFFICER_ROLES`. Officers 3–5 handle assigned reviews. Seniors also handle escalations, team metrics and controlled bulk work.
- Set `CLAIMIQ_REASSESS_OPERATORS` only for authorized operators needing restricted sample or finalized reassessment. Display titles grant no permissions.
- For hosted officer access, request an evaluator account through the submission owner’s private channel. No shared officer password is published.

### Start the pilot

```powershell
$stack = @('--env-file','.env','-f','compose.yaml','-f','compose.pilot.yaml',
           '-f','compose.aws.yaml','-f','compose.llm.yaml')
docker compose @stack config --quiet
docker compose @stack up -d --build
docker compose @stack ps -a
docker compose @stack exec -T ollama ollama pull qwen2.5:1.5b
docker compose @stack exec -T ollama ollama pull all-minilm:latest
docker compose @stack exec -T policy /app/.venv/bin/python -m policy_service.search
Invoke-RestMethod http://127.0.0.1:8002/health/ready
```

The first image build runs frontend unit tests and needs npm registry access. The AWS-named overlay adds the local portal on [port 8080](http://127.0.0.1:8080/). These commands run locally.
PostgreSQL initializes databases and roles on a fresh volume. The one-shot `bootstrap` applies service SQL and broker topology before the APIs and workers start. Expect it to exit successfully. Readiness alone does not verify OCR, SOAP or models.
For deterministic operation omit the LLM overlay, leave the model blank and skip both pulls and indexing.

### Private inputs

The repository excludes the supplied dataset and policy PDFs. Use authorized synthetic inputs only.
The sample directory needs `claims_index.json` and `claims/CLMnnn/` files. The network argument supplies the default for missing network information.

```powershell
$pack = Read-Host 'Absolute path to extracted synthetic pack'
python scripts/sync_samples.py $pack --network true --check-only
python scripts/sync_samples.py $pack --network true --env-file .env
```

Without the pack, sign in and upload a synthetic manual claim using a valid sandbox policy.
For optional original PDF access, verify the edition first. Use an archive outside Git readable by the Document container.

```powershell
$env:CLAIMIQ_POLICY_ARCHIVE = Read-Host 'Absolute private archive directory'
$smart = Read-Host 'SMART PDF path'
$family = Read-Host 'FAMILY PDF path'
$senior = Read-Host 'SENIOR PDF path'
python scripts/index_policies.py --archive $env:CLAIMIQ_POLICY_ARCHIVE --version starr-v1.1 "SMART=$smart" "FAMILY=$family" "SENIOR=$senior"
$stack += @('-f','compose.policy-originals.yaml')
docker compose @stack up -d --no-deps document
```

Keep the same archive setting and overlays on subsequent starts. Stop safely with `docker compose @stack stop`. Retain volumes.

## Evaluation API

Enable only on an authorized deployment with a trusted HTTPS file origin and externally reachable public base.
**POST /api/eval/claims** accepts a JSON body such as

```json
{"claim_id":"DEMO-001","policy_number":"TEST-001","files":["https://files.example/bill.pdf"],"network":true}
```

HTTP 202 returns `{"status_url":"https://claims.example/api/eval/claims/status/aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"}`.
Poll that absolute URL with GET until `ready` or `failed`. Intermediate states are `queued` and `processing`.

```json
{"status":"ready","result":{"decision":"query","payable_amount":0.00,"fields":{"patient_name":"Example Patient","admission_date":null,"discharge_date":null,"diagnosis":null,"total_billed":500.00},"fraud_flags":[]}}
```

Decisions are `approve`, `partial`, `reject`, `query`. Flags are `duplicate_bill`, `impossible_dates`, `total_mismatch`, `name_age_mismatch`.
Conflicting IDs return 409, invalid submissions 422. See [configuration, errors and external checks](docs/EVALUATION_CONTRACT.md).

## Verification

In a clean shell without live integration settings, run the following from the root.

```powershell
./scripts/verify-foundation.ps1
Push-Location frontend
npm ci
npm test
npm run build
node tests/browser.mjs
Pop-Location
```

The foundation script runs locked service tests, Ruff and mypy. The frontend build includes TypeScript checks.
The browser fixture uses a local synthetic API. Run `npm run dev` from `frontend` for the Vite server with Claims on port 8002.
See [integration prerequisites](docs/STATUS.md) for isolated database and running-stack checks.

## AI usage log

**Development.** Codex assisted with service design exploration, implementation, debugging, UI refinement, regression cases and documentation. The project owner directs engineering decisions, reviews changes and performs manual deployment and verification.

**Runtime.** Local Ollama can explain validated policy excerpts and rank existing evidence. Semantic retrieval uses local embeddings and versioned policy clauses. The assistant returns source references and falls back to deterministic evidence when ranking is unavailable. Financial amounts and decisions come from rules and officer actions.

## Known limitations

OCR quality and historical policy availability can require manual clarification. The single-host pilot has no automatic host failover.
External evaluation access, live officer accounts and settlement require separate configuration and verification.
See [architecture and trade-offs](ARCHITECTURE.md) and [security guidance](SECURITY.md).
