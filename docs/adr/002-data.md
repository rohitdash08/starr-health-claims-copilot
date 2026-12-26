# 002 Database per service

Accepted. Each service owns its database, schema and migration credentials.
The pilot shares a PostgreSQL cluster to limit operating cost. Application roles remain separate.
Cross-service identifiers are logical references. Coordinate changes through APIs and messages instead of direct database access.
See [persistence and ownership](../../ARCHITECTURE.md#persistence-and-ownership).
