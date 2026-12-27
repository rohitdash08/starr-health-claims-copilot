# Evaluation API

[Claims intake](../services/claims-service/src/claims_service/intake.py) registers these routes only when `ENABLE_EVAL_API=true`.
The [portal proxy](../frontend/nginx.conf) forwards the two route patterns without officer authorization or cookies.
The host must also route them. A working sample viewer does not establish evaluation availability.

## Configuration

- Set `EVAL_PUBLIC_BASE` to the externally reachable HTTPS origin of the evaluation deployment. The handler builds links from this value rather than request headers. Check the actual returned origin.
- Set `EVAL_FILE_ORIGIN` to the exact trusted HTTPS file origin shared by Claims and the receiver. Replace the example value. Keep local fixture mode disabled.
- Use the same private `INTAKE_KEY` across the internal services and workers. Configure sandbox lookup and keep settlement disabled.
- Run bootstrap, Claims, dispatcher, receiver, assessor, Document, Integration, Adjudication, Policy and their storage and messaging dependencies. The evaluation client needs no officer account.

## POST /api/eval/claims

Send one JSON object with exactly these fields.

| Field | Validation |
| --- | --- |
| `claim_id` | Trimmed string, 1–128 characters, no ASCII control characters. Unique across intake sources. |
| `policy_number` | Same string constraints. Used for sandbox lookup. |
| `files` | Array of 1–64 URL strings, each 1–8192 characters. Each must start with the configured origin followed by a slash. No fragments, backslashes or literal whitespace. |
| `network` | JSON Boolean. Strings and numeric substitutes are rejected. |

See the [synthetic exchange](../README.md#evaluation-api). On acceptance HTTP 202 contains only `status_url`.
Repeating the same validated request with the same claim ID returns the original job. A different payload with that ID conflicts.
File contents are checked asynchronously. The [receiver](../services/document-service/src/document_service/receive.py) disables redirects and environment proxies, limits each file to 20 MiB and the aggregate to 80 MiB, and validates PDF, JPEG or PNG content.
Use a controlled origin. Origin checks alone do not protect against every DNS or network redirection threat.

## GET /api/eval/claims/status/{job}

Follow the returned URL. Treat it as confidential. The UUID identifies one evaluation job.
Poll with a bounded timeout and delay. Intermediate states may be missed.

| HTTP 200 body | Meaning |
| --- | --- |
| `{"status":"queued"}` | Accepted for dispatch |
| `{"status":"processing"}` | Retrieval or assessment in progress |
| `{"status":"failed"}` | Terminal technical failure without a decision |
| `{"status":"ready","result":{...}}` | Terminal business result |

[Result validation](../services/claims-service/src/claims_service/assess.py) requires these keys.

- `claim_type` is required and equals `inpatient` or `daycare`. It describes the stay independently of coverage. When older results omit the field, polling projects same-day stays as `daycare` and otherwise returns `inpatient`. Historical free text is not reprocessed.
- `decision` is `approve`, `partial`, `reject` or `query`. A query can carry a provisional payable.
- `payable_amount` is a finite, nonnegative JSON number in INR.
- `fields` contains `patient_name`, `admission_date`, `discharge_date` and `diagnosis` as strings or null, and `total_billed` as a finite nonnegative number or null.
- `fraud_flags` is an array drawn from `duplicate_bill`, `impossible_dates`, `total_mismatch` and `name_age_mismatch`. It may be empty.

HTTP 404 covers disabled routes and unknown or non-evaluation jobs. HTTP 409 indicates a conflicting claim ID.
HTTP 422 covers schema errors, invalid file origins and malformed UUIDs. Database errors handled by intake return HTTP 503.
The five result keys above are exhaustive. The admission date selects financial rules. From 1 January 2027, eligible day-care stays waive room adjustments and `network: false` adds 15 percentage points to co-pay up to 30% combined. The request, polling states and flags remain unchanged. Use the legacy validator only against a pre-amendment server.

A ready result does not authorize settlement. Review the [classification rules](../ARCHITECTURE.md#evidence-policy-and-financial-decisions), particularly exclusions-only approval, against the organizer's acceptance criteria.

## Verification

After the [foundation setup](../README.md#verification), run the route and schema tests from the repository root.

```powershell
Push-Location services/claims-service
.\.venv\Scripts\python.exe -m pytest -q tests/test_intake.py tests/test_pilot.py
Pop-Location
```

For an authorized **live** check, prepare a private JSON array of synthetic POST bodies using files served from the approved origin.
The [client](../evaluations/check_ready.py) creates durable evaluation jobs and polls each result. Use a dedicated deployment with submission off.

```powershell
$origin = Read-Host 'Authorized evaluation HTTPS origin'
$manifest = Read-Host 'Private synthetic request manifest path'
.\services\claims-service\.venv\Scripts\python.exe evaluations/check_ready.py $origin $manifest
```

Run externally to verify reachability. Separately verify overlapping jobs, isolation, repeated requests, terminal failures and absence of submission effects.
The sequential client alone cannot establish those properties. Keep scoring references outside intake and inference.
