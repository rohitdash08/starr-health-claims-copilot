# ClaimIQ architecture

ClaimIQ keeps the recommendation, the officer’s decision and the insurer’s response as separate records.
Claims coordinates the case. Document owns original evidence. Policy supplies contract terms.
Adjudication computes a proposal. Only Integration communicates with the SOAP sandbox.

## Runtime boundaries

See the [frontend guide](docs/FRONTEND.md) for portal state and navigation. The [pilot composition](compose.pilot.yaml) starts six FastAPI applications and four long-running workers.
The [portal overlay](compose.aws.yaml) serves the built React application. The host proxy is specific to HTTPS deployment.

```mermaid
flowchart LR
  Browser --> Edge[Host Nginx and TLS]
  Edge --> Portal[Portal Nginx and React assets]
  Portal -->|desk and evaluation| Claims
  Claims -->|upload, evidence, originals| Document
  Claims -->|submission and status| Integration
  Claims -->|assistant retrieval| Policy
  Claims -->|assistant ranking| Ollama
  Claims --> CDB[(Claims DB)]
  Document --> DDB[(Document DB)]
  Document --> Archive[Private read-only policy archive]
  Document -. optional name reading .-> Ollama
  Policy --> PDB[(Policy DB and pgvector)]
  Policy --> Ollama
  Integration --> IDB[(Integration DB)]
  Integration --> Redis
  Integration --> SOAP[SOAP sandbox]
  Identity[Identity service: health probes only]
```

Identity is separately deployable. Claims currently authenticates officers and owns their sessions.
Ollama and the private PDF mount are optional. The original PDF viewer and the structured wording catalogue have different storage paths.

```mermaid
flowchart LR
  CDB[(Claims DB)] --> Dispatcher
  Dispatcher --> RabbitMQ
  RabbitMQ --> Receiver
  Receiver -->|start, received, failed| Claims
  Receiver -->|HTTPS GET| Origin[Approved file origin]
  Receiver --> DDB[(Document DB)]
  Assessor[Claims assessor] <--> CDB
  Assessor -->|extract| Document
  Assessor -->|lookup| Integration
  Assessor -->|assess| Adjudication
  Adjudication -->|wording and search| Policy
  Reconciler[Integration reconciler] <--> IDB[(Integration DB)]
  Reconciler --> Redis
  Reconciler --> SOAP[SOAP sandbox]
```

The Integration client uses the sandbox operations `Login`, `GetPolicy`, `SubmitClaimDecision` and `GetClaimStatus`.
Redis coordinates limited-use session tokens, login locks and invalidation. Persistent submission state stays in PostgreSQL.

The dispatcher and assessor belong to Claims. The receiver belongs to Document.
The reconciler uses Integration’s own persistence and SOAP client. These workers run separately from HTTP request handlers.

## Claim processing

```mermaid
sequenceDiagram
  participant U as Client or officer
  participant C as Claims
  participant R as Dispatcher, RabbitMQ and receiver
  participant W as Assessor
  participant D as Document
  participant I as Integration
  participant A as Adjudication
  participant P as Policy
  alt External evaluation
    U->>C: POST /api/eval/claims
    C->>C: Commit intake and outbox
    C-->>U: 202 with status_url
    C--)R: Dispatch job asynchronously
    R->>C: Obtain authorized file URLs
    R->>R: Fetch and store validated documents
    R->>C: Report receipt or failure
  else Manual intake
    U->>C: POST /desk with files
    C->>D: Upload and validate
    D-->>C: Receipt
    C-->>U: 202 with job
  end
  loop Initial assessment or requested revision
    W->>W: Lease eligible work in Claims DB
    alt New evidence or fresh extraction
      W->>D: Extract active documents and OCR pages
      D-->>W: Fields, lines, sources and issues
    else Verified reuse
      W->>W: Read prior evidence and apply authorized corrections
    end
    W->>I: Get policy membership via SOAP
    W->>A: Documents, membership, network and replay context
    opt No saved terms
      A->>P: Request structured wording
    end
    A->>A: Check eligibility, inconsistencies, fraud and ledger
    opt Grounded explanation
      A->>P: Verify applicable clause and wording
    end
    A-->>W: Recommendation and provenance
    W->>W: Validate and persist under attempt guard
    U->>C: Poll status or inspect workspace
    opt Authorized review needs more evidence
      U->>C: Record request and supporting documents
      C->>D: Append evidence batch
      C->>C: Save prior assessment and queue revision
    end
  end
  opt Authorized manual decision
    U->>C: Record decision with ownership and revision
    C->>C: Persist review and audit event
    opt Explicit submission enabled and eligible
      U->>C: Confirm submission separately
      C->>I: Send immutable reviewed decision
      I->>I: Persist request, submit and reconcile
    end
  end
```

Evaluation clients poll [the contract endpoint](docs/EVALUATION_CONTRACT.md). They cannot initiate officer actions.
Manual uploads use synchronous receipt followed by asynchronous assessment. The private sample importer uses
`/internal/samples` and records sample provenance. The portal never proxies that route.

## Persistence and ownership

One PostgreSQL cluster provisions separate databases, runtime roles and migration roles.
All tables below use the local `app` schema. Each diagram edge is a database-local relationship.

```mermaid
erDiagram
  eval_intake ||--o| eval_outbox : dispatches
  eval_intake ||--o{ claim_audit : records
  eval_intake ||--o{ reassessment : retains
  eval_intake ||--o{ processing_event : tracks
  eval_document ||--o{ eval_ocr : yields
  eval_ocr ||--o{ eval_bill_key : indexes
  starr_submission ||--o{ starr_checks : reconciles
```

| Owner | Records and invariants |
| --- | --- |
| [Claims](services/claims-service/src/claims_service/intake.sql) | `eval_intake.job` is a UUID. `claim_id` is unique. `source`, `status`, `review_state` and `reviewed_at` separate provenance, automation and human review. `assigned_to`, `assigned_at` and `ownership` fence writes. |
| Claims | `request` and the latest successful `assessment` are JSONB. The latter contains `result`, `documents`, `ledger`, `reasons`, `citations` and, where available, `terms_snapshot`. Fraud flags live in the result. |
| Claims | `eval_outbox.sent_at` tracks publication. `processing_event` is keyed by job, revision, attempt and stage. `reassessment` stores `previous`, `prior`, `payload`, actor, attempts, lease and timing. Revision zero denotes initial processing. |
| Claims | `claim_audit` stores actor, event, timestamp and detail. The runtime role cannot update or delete audit rows. Evidence requests are request events paired with resolution events by request ID. `officer_session` stores token hashes, officer IDs and expiry. |
| [Document](services/document-service/src/document_service/intake.sql) | `eval_document` keeps bytes, SHA-256, type, pages and batch by job and ordinal. `eval_ocr` keeps versioned page evidence. `eval_bill_key` indexes fingerprints for duplicate checks. |
| [Policy](services/policy-service/src/policy_service/vectors.sql) | `policy_chunks` stores quotations and 384-dimensional embeddings by plan, version, model and clause. Structured terms come from the service catalogue. Original files live outside PostgreSQL. |
| [Integration](services/integration-service/src/integration_service/submission.sql) | `starr_submission` uses claim ID, unique request ID, payload hash, officer, expected decision and amount, attempts, reference and remote status. `starr_checks` retains reconciliation observations. |
| Identity and Adjudication | Database roles are provisioned. The pilot has no business tables for these services. Adjudication returns its computation to Claims. |

Job UUIDs link Claims and Document logically. Claim IDs link Claims and Integration logically.
There are no cross-service foreign keys. Claims stores evidence snapshots for reproducibility. Document retains the original bytes.

## Evidence, policy and financial decisions

[Document](services/document-service/src/document_service/evidence.py) validates uploads, extracts pages and retains OCR revisions.
Officers can inspect lines, confirm supported fields or provide reasoned corrections. A correction overlays a checked original value.
Supporting evidence, supplementary invoices, replacements and clarifications have distinct intake categories.
Replacement metadata selects retired ordinals for the active assessment. Prior pages remain available.
Ambiguous or repeated invoices require verification. A new file alone does not resolve an unrelated hold.

[Adjudication](services/adjudication-service/src/adjudication_service/assessment.py) uses the sandbox policy record, admission dates, extracted evidence and structured terms.
The [review graph](services/adjudication-service/src/adjudication_service/workflow.py) coordinates checks and validation.
The following limits are the values in the [pilot catalogue](services/policy-service/src/policy_service/wording.py).

| Plan | Normal room / ICU per day | Cataract cap | Co-pay |
| --- | --- | --- | --- |
| SMART | 1% / 2% of sum insured | ₹40,000 | 10% from age 61 at admission |
| FAMILY | ₹6,000 / ₹12,000 | ₹35,000 | None |
| SENIOR | ₹5,000 / ₹10,000 | ₹30,000 | 20% |

### Admission-date rules and provenance

[Adjudication](services/adjudication-service/src/adjudication_service/policy_year.py) resolves legacy or M7 solely from the admission date. Invalid, missing or conflicting admission evidence leaves the version unresolved and the recommendation on hold. Discharge determines stay evidence only. Corrections re-run the resolver on overlaid evidence while historical terms and citations remain pinned. Each new assessment stores `policy_rules` in existing JSON alongside the result, including the version, effective date, evidence references, waiver, network source, rates, base and deduction. The authority for M7 is the Starr Health client amendment effective 1 January 2027. It has no attributed PDF page or clause. The assistant can rank persisted facts and cannot select rates or coverage.

Same-date stays or explicit discharge wording identify day-care independently of coverage. An explicit overnight stay may qualify on adjacent dates. Available times must support a duration under 24 hours. Date-only evidence supplies no clock times. Unclear, contradictory or unsupported cases require review. Only eligible M7 stays skip the minimum stay and both room adjustments.

Evaluation Booleans pass unchanged. For individual manual claims, a verified hospital record or unambiguous high-confidence hospital status declaration can supply missing status. There is no directory lookup by name. Unknown M7 status holds payment for verification. An owner can record a single-claim correction with a reason through reassessment, subject to existing senior and finalized-claim controls. The revision retains actor, request time, status and reason. Successful corrections take precedence on later replay. Public samples and bulk actions cannot set status.

1. Resolve admission, diagnosis, policy coverage and waiting periods. Missing or contradictory inputs can produce a hold.
2. Classify bill lines. Apply the room eligibility ratio to room and proportionate services under 4.1 and 4.2. Exclude 5.1 items and charges blocked by applicable waiting periods.
3. Apply the cataract limit where relevant. Legacy ordering remains co-pay, sum insured and bill ceiling. M7 limits the base by sum insured and bill ceiling first, then applies the plan rate plus 15 percentage points for non-network hospitals once, capped at 30%. Bilateral cases can require verification of the eye count.
4. Use Decimal and half-up rounding to paise. Allocate the rounded target by differences between cumulative rounded amounts. Independently rounded pre-cap lines can produce a small display adjustment.
5. Unresolved issues or flags produce `query` with a provisional amount. Otherwise zero payable produces `reject`, reduced eligible payment produces `partial`, and full eligible payment produces `approve`. The exclusions-only rule can approve below the gross bill.

### Fraud and clarification

| Signal | Supporting evidence and limits |
| --- | --- |
| `duplicate_bill` | Cross-claim pixel, content or invoice matches and repeated bill evidence. Identical copies with matching extraction inside one claim can be counted once. Similarity requires investigation. |
| `impossible_dates` | Inconsistent source dates or discharge before admission. Missing dates can require clarification separately. |
| `total_mismatch` | Reconcilable bill items sum to a different amount from the printed total. Incomplete or provisional OCR has separate checks. |
| `name_age_mismatch` | Material name disagreement or an age spread greater than one year across available evidence. Spelling uncertainty and crossing the co-pay age boundary can trigger verification separately. |

Flags are investigation signals. Scans, abbreviations and incomplete invoices can limit the evidence.
Reassessment carries forward independent concerns and rechecks supported corrections.

### Historical fidelity and AI

A saved terms snapshot is authoritative. Citation-only replay requires matching provenance across one complete catalogue edition.
The [frozen earlier edition](services/policy-service/src/policy_service/legacy_terms.py) preserves shorter excerpts issued under the same version.
A mismatched snapshot or unverifiable set of references blocks replay. This protects historical wording but does not reconstruct a missing historical membership record.

The [private archive](scripts/index_policies.py) binds plan and version to a content digest.
Document verifies the file and locates the quotation. The viewer can show a page without a precise highlight or report unavailable evidence.
Indexing a PDF does not install new financial rules.

Policy embeds curated clauses locally. Retrieval filters by plan and version and checks excerpts against the catalogue.
Optional model text explains a verified clause. The assistant ranks supplied facts and returns evidence references.
Neither model output nor vector similarity sets payable amounts, records decisions or calls settlement.

## Reliability and concurrency

- **Intake.** Claims commits evaluation intake and outbox together. Repeating an identical request reuses the job. Dispatch can repeat. The receiver checkpoints stored documents, uses bounded retries and reports receipt to Claims.
- **Workers.** PostgreSQL row locks with `SKIP LOCKED`, leases and attempt guards coordinate assessors. A stale attempt cannot publish over a newer attempt. Reassessment retries transient failures up to three attempts. Recognized permanent replay conflicts stop early.
- **Review.** [Assignment transitions](services/claims-service/src/claims_service/operations.py) lock the claim and check ownership and revision. Only one competing acquisition can succeed. A stale tab must refresh after conflict. Release, handover, escalation and senior reassignment record reasons.
- **Revisions.** A unique job/token pair deduplicates requests. The first reassessment captures the original result. Success replaces the active assessment while failure leaves it available. A finalized review remains in the audit history. Reassessment never resubmits it.
- **Assistant.** The [queue](services/claims-service/src/claims_service/assistant.py) coalesces in-flight work by actor, job, revision and question within a process. Claims verifies the revision before and after ranking. Default capacity is one active and four waiting, with a 25-second wait and 100-second request deadline. A PostgreSQL advisory lock coordinates assistant inference across processes. Saturation can return evidence fallback or HTTP 429 with retry guidance. The lock does not reserve all Ollama capacity.
- **Settlement.** Only the recording officer can explicitly submit an eligible, reviewed manual decision. Integration requires a separate officer key and enabled submission. It persists the request before I/O, rejects changed payloads and checks uncertain outcomes before retry. Reconciliation compares remote status and expected values. Investigate unresolved references before further action.

## Security and privacy

Claims reads configured officer credentials and checks permissions server-side. Login issues an eight-hour, HttpOnly, SameSite Strict cookie scoped to `/desk`.
Secure-cookie behavior depends on HTTPS detection or the configured public base. Terminate TLS at a trusted proxy and restrict direct service access.
Role configuration grants senior privileges. Display profiles are descriptive. History shows current roles where historical roles were not stored.

The public sample viewer is restricted to imported samples. Original policy access requires authentication and matching claim citations.
Evaluation status URLs are bearer-like capabilities. Do not publish or log them. Intake restricts the configured file origin, rejects redirects during retrieval and limits bytes.
Use a trusted origin and network egress controls. The code does not establish independent DNS pinning or comprehensive private-address filtering.

Treat source files, OCR, session data, policy documents, backups and configuration as sensitive. Restrict host and database access.
Keep model processing and persistent data in the approved region. Verify sandbox routing, backups and external origins separately.
See [security guidance](SECURITY.md). No regulatory certification is implied.

## Five-officer pilot and measurement

Three claims officers acquire available cases, inspect sources and record permitted decisions.
Two configured seniors can accept escalations, recover inactive assignments with reasons, supervise workload and initiate eligible bulk work.
Ordinary decisions do not require universal senior approval. Restricted reassessment uses a separate operator list.

| Measure | Definition |
| --- | --- |
| Workload | Open assignments by current owner. Unassigned, awaiting evidence, senior review and reassessment are operational filters that can overlap. |
| Completed and overrides | Review events by recording officer. Override rate uses changed decision or amount divided by completed reviews. |
| Turnaround | Mean and median from creation to recorded review. Includes waiting and processing. |
| Processing | Initial processing start to readiness where recorded. Officer averages use reviewed cases. |
| Review and waiting | Mean accumulated under-review time per officer/job and total awaiting-evidence time, subtracting overlapping reassessment intervals. These are elapsed intervals, not measured keyboard activity. |
| SLA and activity | Optional hours from readiness to review or current time. Escalations, requests and reassessments count audit events. Outstanding requests exclude resolved IDs. |

Monitor failed attempts, unresolved submissions and unassigned ageing alongside turnaround. Reassign stalled work explicitly.
Missing historical events limit comparisons. No target throughput or officer performance is inferred from the sample set.

## Deployment and recovery

### Policy-year rollout

1. Verify an encrypted recovery point in Mumbai, record image digests, claim and revision counts, outstanding job IDs and queue depth. Pause new submissions and reassessments. Stop consumers taking new leases. Allow active leases to finish or expire safely and confirm no old worker can publish a late result. Preserve queued requests and evidence.
2. With consumers paused, replace adjudication, claims API, assessment and revision workers, and the workbench as one release. Verify image versions and health. Old queued requests keep their Boolean and resolve by admission when consumed. No DDL, reimport, purge or mass reassessment is required.
3. Verify both cutoff dates, false network, legacy polling and correction replay on isolated synthetic data with submission disabled. Resume only matching consumers, reconcile pending jobs and historical counts, then reopen intake. Monitor holds, failures and ledger differences.
4. For rollback pause intake and consumers again, retain new revisions and audit records, and restore the previous compatible image set together. Keep amended and unresolved work paused until a compatible fix is available. Older workers cannot honor M7 corrections or nullable status. Keep the new polling contract available through a compatible reader or suspend evaluation during rollback. Never restore over live history to undo a code release.


The owner reports a single-host deployment in AWS Mumbai on Ubuntu 24.04, with two vCPUs, 8 GiB RAM and encrypted storage.
[Compose orchestration](deploy/stack.sh) runs the pilot locally on the host. [Host Nginx](deploy/https.sh) terminates HTTPS, limits public routes and forwards to the portal.
Certbot obtains a short-lived IP certificate. A systemd timer schedules renewal and reloads Nginx after successful renewal.
Monitor expiry, renewal failures, disk usage, queue depth, CPU credits and model latency.

Back up service databases, configuration, private archives and persistent volumes before upgrades.
Pause new writes, allow in-flight work to finish and retain matching application images. Verify bootstrap completion and health before reopening access.
On recovery restore compatible images and data, inspect outstanding leases and outbox records, and reconcile external references before replaying work.
A database restore cannot reverse a remote settlement. Exercise restoration on an isolated host.

## Engineering trade-offs

| Choice | Benefit | Cost or constraint |
| --- | --- | --- |
| Deterministic adjudication | Traceable ledger and repeatable rounding | New rules require implementation and tests |
| Local inference | Control over evidence processing | CPU contention, model downloads and fallback |
| Asynchronous assessment | Intake remains responsive during OCR | Polling, leases and replay handling |
| Service-owned databases | Explicit ownership and failure boundaries | Multiple migrations and logical references |
| Self-hosted infrastructure | Direct control over placement and configuration | Team owns patching, monitoring and recovery |
| Retained source and revision history | Decisions can be reconstructed | Storage growth and retention obligations |
| Exact historical replay | Prevents silent wording changes | Some legacy cases need intervention |
| Single host | Low pilot operating complexity | Shared failure domain and no automatic failover |

Scale OCR and assessment workers separately after measuring contention. Preserve database fencing, bound inference concurrency and plan broker, database and storage redundancy before increasing availability commitments.
