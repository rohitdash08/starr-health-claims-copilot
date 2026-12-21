# 002 Database per service

Accepted for Phase 0A.

Shared tables would couple deployments. Each service exclusively owns its future database, schema and migrations for its domain. Other services must use explicit service contracts. Cross-domain operations will require coordination across those contracts. No database, credentials or connection code are introduced in this phase.
