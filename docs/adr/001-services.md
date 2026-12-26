# 001 Independent services in one repository

Accepted. Each domain has its own FastAPI package, development environment, lockfile, tests and Dockerfile.
A single repository supports coordinated contract review. Services communicate through HTTP or messages and never import another service's Python package.
Shared convention changes require verification across all six packages. See [runtime boundaries](../../ARCHITECTURE.md#runtime-boundaries).
