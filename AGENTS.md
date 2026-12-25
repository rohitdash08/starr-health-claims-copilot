# ClaimIQ contributor guide

ClaimIQ is an active microservices-based claims adjudication platform. Business workflow development is authorized within the assigned task. Current developer instructions define scope. Read docs/STATUS.md for project context and update it after meaningful milestones. Defer M7 until V1 deployment and verification.

## Development

- Preserve service ownership, API boundaries and database isolation. Each service owns its packages, dependencies, configuration, tests and data. Never import another service or access its tables.
- Follow existing Python 3.12, uv, React and TypeScript conventions. Set UV_CACHE_DIR to the absolute repository .uv-cache path in each shell.
- Local Docker infrastructure, isolated tests, test database migrations and benchmarks are permitted within scope. Preserve persistent volumes, historical claims, recommendations, officer decisions, audit history and SOAP references.
- Run relevant automated tests, lint, formatting, type checks and builds. Run ./scripts/verify-foundation.ps1 sequentially. Report verified results and unresolved limitations.

## Evaluation and data protection

- Preserve the exact challenge evaluation API contract. Read docs/EVALUATION_CONTRACT.md when available. If absent or outdated, use official challenge requirements, existing API schemas and regression tests. Official requirements take precedence. Run external regressions for affected changes.
- Never use gold labels during inference or add claim-specific business logic. Preserve deterministic Decimal calculations, policy citations and traceability to original evidence.
- Use local Ollama inference. Bedrock and external AI providers are unavailable for this deployment.
- Maintain India data residency. Never expose credentials, private datasets or sensitive claim information. Keep challenge archives and extracted inputs untouched. Keep private data and environment files outside Git.
- Never trigger SOAP settlement from evaluation, reassessment or automated tests.

## Review

Defer README, ARCHITECTURE, CHANGELOG and release documentation updates until the designated documentation review. Rohit personally reviews and performs Git operations. Never stage, commit, push, merge or switch branches.
