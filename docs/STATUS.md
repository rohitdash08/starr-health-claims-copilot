# ClaimIQ project status

Sprint 5 work is on feature/officer-workbench. This record distinguishes prior pilot observations from the current working tree. Current developer instructions define scope.

## Platform

Six Python 3.12 FastAPI services own separate data and configuration. Identity handles identity infrastructure. Claims owns intake, queues, officer sessions, audit and recommendations. Document stores original files, Tesseract OCR and page evidence. Policy retrieves versioned clauses. Adjudication runs LangGraph checks, fraud detection and deterministic Decimal calculations. Integration handles SOAP lookup and separately controlled submission and reconciliation. PostgreSQL provides persistence, RabbitMQ supports asynchronous processing, and React with TypeScript provides the workbench.

The officer experience includes private imports, document previews, line reconciliation, a claim-grounded assistant and a public read-only sample workspace. Local Ollama uses all-minilm embeddings for exact cosine search over curated policy excerpts, Qwen 2.5 1.5B for explanations and Moondream for cropped name rereads. Models cannot independently authorize payment. All three models were previously installed. No fresh live inference is claimed here.

## Measurement and evaluation

- Historical pilot using review-v1 reported 60/60 imports, 286/286 matching attachment hashes and 60/60 recommendations with citations and Qwen explanations. Historical 20-case results were extraction micro-F1 0.95, decision accuracy 65%, payable MAE INR 0.107 and 20/20 within INR 1.
- Current workflow uses review-v1.2. Historical assessments are stale. Eligible-expense approval can differ from a billed-total gold label. Keep disagreements visible and preserve paise.
- Sprint 2 added isolated benchmark reuse of local models. See Sprint 5 for the latest owner-reported processing result. No complete authorized lookup replay was found in .discovery, hosted SOAP residency is unconfirmed and .env.pilot has been restored. Keep settlement disabled.
- Evaluation intake accepts URL strings and Boolean network. Ready polling returns status plus nested result. The archived contract's health-only note and tentative top-level result assumption are outdated relative to code. Five offline benchmark tests passed. The described external live validator is absent. The organizer brief confirms flag-controlled asynchronous POST /api/eval/claims and status_url polling. Sequential hidden submissions, planted fraud and deployed reachability still need external verification. Official approve means full payment and partial means less than billed. The retained eligible-expense interpretation can approve below billed when only contractual exclusions remain.

## Delivery status

| Area | Evidence and remaining work |
| --- | --- |
| M1 · Discovery and rollout | Partial. Architecture and residency approach exist. Validate five-officer pilot, success metrics, risks, mitigations and rollout evidence. |
| M2 · Ingestion | Multi-file async intake, retry, progress, page classification, OCR, fields and structured charges implemented. Historical import evidence above. |
| M3 · Adjudication | Room and proportional deductions, co-pay, sub-limits, waiting periods, exclusions, line reasons and cited explanations implemented. Current accuracy unmeasured. |
| M4 · Fraud and quality | Duplicate bills, date inconsistencies, bill reconciliation and name/age checks implemented. Reassess false alarms against labelled evidence. |
| M5 · Officer workbench | Queue, highlighted sources, reasoned reviews, audit and turnaround metrics implemented. Verify all field links and new actions on live staging. |
| M6 · Core | SOAP adapter, session renewal, retry, idempotency, submission and reconciliation code present. Live integration acceptance outstanding. No settlement authorized here. |
| M7 | Deferred until V1 deployment and verification. Preserve policy version and effective-date extension points. |
| G1 · Evaluations | F1, decision, payable error and latency reporting exist. Validate stage coverage and INR cost per claim. |
| G2 · Auditability | Worker, review, correction and core events exist. Full event coverage needs verification. |
| Engineering and bonus | Tests, Compose stack and claim-grounded assistant exist. Clean on-prem install and public deployment unverified. Handwritten Hindi support unverified. |
| Sprint 3 | Reviewed and committed by owner. PR opened. Versioned individual and selected reassessment, officer corrections, identity checks, evidence actions and comparison UI are implemented locally. Test PostgreSQL verified populated migration, concurrency, retries, stale fencing and preserved references with simulated downstream services. Chrome verified sign-in, two-claim bulk processing, field correction and history against the actual claims API and isolated PostgreSQL with simulated downstream responses. A separate fixture checked unavailable vision. No pilot migration or refresh. |

## Sprint 3 verification

- Sequential Python 3.12 checks passed across all six services. 239 tests passed and two opt-in tests skipped. Ruff lint, formatting and strict mypy passed. The isolated pgvector suite subsequently passed with fixture embeddings. Live Ollama assistant testing remains open.
- Disposable PostgreSQL 16 tests included real Tesseract on generated invoices, duplicate checks, fresh OCR revision reuse, and integration recovery using simulated SOAP. Five offline evaluation tests and 25 frontend tests passed. The TypeScript and Vite production build passed.
- Apply the additive reassessment section of claims intake.sql under the claims migrator before deploying the new worker and desk. Configure CLAIMIQ_REASSESS_OPERATORS as comma-separated officer IDs for sample or finalized work. Public viewers and evaluation jobs cannot request refresh. Changed OCR anchors fail closed and retain the last result.

## Sprint 4 local verification

- Initial and repeat assessments share identity checks. Material conflicts still require review. OCR revision tesseract-eng-v4 covers grouped amounts and page classification. The workflow label remains review-v1.2, so record the code revision separately for comparisons.
- Reindex corrected policy excerpts before rollout. Across six topic probes each for Family, Smart and Senior, local all-minilm and pgvector retrieval improved first-place clause matches from 6/18 to 18/18 and top-three matches from 15/18 to 18/18. These probes do not measure claims accuracy.
- Isolated generated fixtures exercised real OCR, LangGraph, Qwen, officer confirmation, fresh extraction, history, bulk jobs, a retained total mismatch and failure recovery. Two sequential evaluation uploads returned 202 and completed via polling. The repeated bill triggered a duplicate query. Simulated Login and GetPolicy only, zero submission rows. Moondream returned UNKNOWN on real crops and left evidence unchanged.
- Six service suites passed 260 tests with two optional skips. Ruff, formatting, strict mypy, seven separate pgvector checks, 13 evaluation and benchmark tests, 25 frontend tests and the production build passed.
- Pilot evaluation and submission disabled. Configure CLAIMIQ_REASSESS_OPERATORS before privileged refresh. Confirm India-only edge handling, processing and log storage for hosted SOAP before running 20 gold cases, then all 60. No fresh dataset scores or pilot changes.

## Sprint 5 officer workbench

- The owner reported 60 synthetic claims processed, 60 verified policy explanations and zero processing failures. No benchmark was run during this UI sprint.
- Implemented public landing and sign-in flows, configurable officer presentation, filtered queue metrics, linked review tasks, itemised deduction and citation views, and on-demand policy member comparison. Public sample access remains read-only. Display titles confer no permissions.
- Focused frontend and claims-service tests passed with mocked service boundaries. TypeScript checked without emitting files. Full build, browser acceptance at desktop and mobile widths, live filtered PostgreSQL queries and the member lookup remain for manual verification.

## Next milestones

1. Complete owner review and staged end-to-end regression checks. Validate the claims migration and operator permissions in staging. Exercise fresh OCR, lookup and adjudication together with authorized synthetic inputs.
2. Establish India-resident lookup access, run the isolated 20-case benchmark and investigate extraction, fraud and decision differences. Verify live evaluation isolation and zero settlement side effects.
3. Complete V1 deployment, monitoring, recovery and officer acceptance checks. Review release documentation separately. Revisit M7 after verification.

## Release gates

Organizer deadline is 27 December 2026 at 11:59 PM IST. Verify public repository creation after 21 December, meaningful history and absence of secrets. Check incognito access and maintain deployment through 31 January 2027. Release review must cover setup, configuration, test logins, feature and AI usage logs, diagrams, data model, trade-offs, evaluation routes and tool names. Demonstrate deterministic calculations, officer evidence and change isolation. M7 requirements have been received and remain deferred.

## Sprint 5.1 verification

- Fixed the cookie guard rejecting POST /desk. Added receipt checks, audited retry for eligible manual failures and separate unavailable or unknown policy messaging. No migration or evaluation endpoint changes.
- Implemented stepped intake, dedicated queue and overview, server-side attention metrics, feature bundles and responsive evidence review. See [frontend architecture](FRONTEND.md).
- Passed 35 frontend tests, TypeScript, Vite production build and 21 focused Claims tests. The cookie regression uses mocked database and document boundaries. Strict mypy passed for the two changed Claims modules.
- Headless Chrome with isolated synthetic responses checked landing, sample restrictions, queue and review widths of 1920, 1440, 1366, 1024 and 390 pixels. Nine complete fixture rows at 1366 × 768. Tested double submit, refresh, failure and retry. The entry script measured 241.31 kB before compression versus the previous local 293.70 kB single script. Deferred chunks are additional.
- Live PostgreSQL projections, full officer intake through OCR and policy lookup, real correction and reassessment journeys, and external evaluation regression remain unverified for this increment. No live settlement or benchmark run.
