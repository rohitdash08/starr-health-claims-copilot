# ClaimIQ — Starr Health Claims Copilot

Phase 0A provides six independent FastAPI applications. Only health probes are implemented.

## Local setup

From the repository root in PowerShell 7.4+ with uv and Python 3.12 installed, run

    ./scripts/verify-foundation.ps1

The script syncs locked development environments and runs pytest, Ruff lint and format checks, and strict mypy sequentially. It restores the shell cache settings on exit. A first sync needs registry access.

Start one service after verification using its row below.

| Service | Default port | PowerShell command |
| --- | --- | --- |
| identity-service | 8001 | `.\services\identity-service\.venv\Scripts\python.exe -m identity_service` |
| claims-service | 8002 | `.\services\claims-service\.venv\Scripts\python.exe -m claims_service` |
| document-service | 8003 | `.\services\document-service\.venv\Scripts\python.exe -m document_service` |
| policy-service | 8004 | `.\services\policy-service\.venv\Scripts\python.exe -m policy_service` |
| adjudication-service | 8005 | `.\services\adjudication-service\.venv\Scripts\python.exe -m adjudication_service` |
| integration-service | 8006 | `.\services\integration-service\.venv\Scripts\python.exe -m integration_service` |

Local launchers default to 127.0.0.1. Dockerfiles explicitly bind 0.0.0.0. Export variables from each service example in your shell. Settings read process variables. Override a port with the uppercase service prefix, for example `$env:CLAIMS_PORT = '9002'`. Valid ports are 1–65535.

GET /health/live returns the service name and status alive. GET /health/ready returns the name and status ready once the app is initialized. There are no external dependencies to probe.

Each Dockerfile uses its own service directory as build context. Keep private resources outside all build contexts. External evaluation checks live in evaluations/. See [contract and test commands](docs/EVALUATION_CONTRACT.md).

See [progress](docs/STATUS.md), [service boundaries](docs/adr/001-services.md) and [data ownership](docs/adr/002-data.md).

See [architecture and proposed contracts](ARCHITECTURE.md) and [current status](docs/STATUS.md) for Phase 0B and 0C discovery.
