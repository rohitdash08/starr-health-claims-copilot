# 001 Independent services in one repository

Accepted for Phase 0A.

The six domains need independent releases while sharing review and verification conventions. Each services directory entry is a standalone FastAPI package with its own settings, tests, Dockerfile, Python 3.12 environment and uv lock. Only the download cache is shared. Changes to common conventions require checking all six packages. No cross-service Python imports.
