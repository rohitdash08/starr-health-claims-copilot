# Phase 0A recovery

- A complete. Verified main, write/read/removal, dataset exclusions and local uv cache. Windows sandbox helper failed at process creation. PowerShell worked with escalation.
- B complete. Identity locked and synced on Python 3.12.10. Seven tests, lint, formatting and strict mypy passed.
- claims-service verified on port setting 8002. Seven tests and all static checks passed.
- document-service verified on port setting 8003. Seven tests and all static checks passed.
- policy-service verified on port setting 8004. Seven tests and all static checks passed.
- adjudication-service verified on port setting 8005. Seven tests and all static checks passed.
- integration-service verified on port setting 8006. Seven tests and all static checks passed.
- C complete. All six use independent locks and environments. Health tests use HTTPX directly.
- D complete. README, two accepted ADRs, Dockerfiles, verification script and placeholders added. Container builds excluded from this run.
- E complete. Full sequential locked verification on CPython 3.12.10 passed 42/42 tests, Ruff lint and formatting, and strict mypy across six services. Both challenge paths remain ignored and untracked. Nothing staged. PHASE_0A_READY_FOR_REVIEW. Stop here for review.
