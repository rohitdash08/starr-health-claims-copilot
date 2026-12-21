# ClaimIQ architecture

Implemented today are six independent Python 3.12 FastAPI health applications, validated settings and local discovery tooling. Everything below is a design decision or proposed contract.

## Ownership and proposed contracts

Use PostgreSQL with pgvector from the first persistence milestone. Six isolated databases with dedicated roles. No shared tables. Version HTTP paths under /v1.

| Owner | Entities | Proposed interface |
|---|---|---|
| Identity | officer, role, grant, audit | GET /me returns scoped permissions |
| Claims | claim, assignment, state history, officer action | POST /claims accepts an idempotency key and document references, returns 202 and claim ID. GET /claims/{id} returns state and version |
| Document | object, page, extraction, field evidence, claim chunk and embedding | POST /claims/{id}/documents returns document ID. POST /claims/{id}/search requires officer access and returns page citations |
| Policy | plan, wording version, clause, chunk and embedding | POST /policies/search takes plan, effective date and query, returns ranked clauses and source pages |
| Adjudication | assessment, line ledger, signal, recommendation, override history | GET /claims/{id}/assessment exposes calculation, unresolved facts and citations |
| Integration | policy snapshot, request, attempt, reconciliation | POST /policy-lookups accepts policy number, returns snapshot ID and typed facts. No submission without explicit approval |

Policy owns policy retrieval. Document filters by authorized claim before both search paths. Combine PostgreSQL keyword ranks and exact vector similarity by reciprocal rank fusion. Key reusable vectors by access scope, normalized content hash, preprocessing version, model ID, version and dimensions. Retain per-source citations. Recompute changed chunks only, backfill new model versions separately and switch after validation. Benchmark recall, latency and RAM before HNSW.

## Proposed sequence

1. Establish ownership and authorization. Ingest through local storage abstraction, later private S3. Preserve immutable originals. Check hashes, render, deskew, classify by heading and layout, OCR with boxes, reconcile totals and dates. Route uncertain handwriting to review.
2. Fetch SOAP snapshot and matching policy version. Capture onset, accident, continuous cover, DOB at admission, remaining benefit, duration, procedure and eye, room segments, quantities and categorized line amounts. Flag missing facts.
3. Use Decimal for a reproducible deduction ledger. Keep provisional amount, investigation signals and decision independent. Each field carries claim, document version, page, box, observed and normalized value, confidence and extractor version. Each signal links compared evidence, rule version, discrepancy, severity and review outcome.
4. Claims tracks received → extracting → assessing → officer review → authorized → submission pending → reconciled. Queries return to evidence collection. Reconcile uncertain submissions before retries.
5. Reserve M7 extension points for versioned extractors, rules, retrieval providers and bounded LangGraph steps with explicit inputs, budgets and human gates. Confirm M7 acceptance criteria before implementation. Keep evaluation outside services.

## Deployment target only

Owner manages Compose, CI and infrastructure. One Mumbai EC2 instance, Nginx, RabbitMQ and Celery, Redis only where needed. Budget about USD 100 through 31 January 2027. Verify actual costs and India-only Bedrock inference before use. Development providers restricted to approved synthetic fixtures. No resources provisioned by discovery.

## External evaluation boundary

The [mandatory evaluation contract](docs/EVALUATION_CONTRACT.md) overrides internal versioned route conventions. Claims must expose POST /api/eval/claims behind ENABLE_EVAL_API through the real pipeline. Independent scoring remains outside the services. Implementation pending.
