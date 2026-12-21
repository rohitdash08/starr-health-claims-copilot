# ClaimIQ contributor guide

Read docs/STATUS.md before continuing. Stay within the approved phase.
Keep challenge archives and extracted data private and untouched. Never stage them or local environment files.
Each service owns its package, dependencies, configuration, tests and future database. Never import another service or access its tables.
Use Python 3.12 and set UV_CACHE_DIR to the absolute repository .uv-cache path in each shell.
Run ./scripts/verify-foundation.ps1 sequentially. Record verified progress and blockers in docs/STATUS.md.
Do not start infrastructure or implement business workflows in Phase 0A.
