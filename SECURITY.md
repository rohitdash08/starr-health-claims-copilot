# Security

Report suspected vulnerabilities or exposed data privately to the repository owner. Include reproducible steps using synthetic values.
Do not put documents, claim identifiers, polling URLs, session cookies, sandbox responses or credentials in public issues.

- Keep environment files, licensed policy originals, claim packs, OCR output, model caches, backups and reports outside Git and Docker build contexts. Inspect staged files and repository history before publication. Rotate exposed credentials.
- Officer passwords are supplied through configuration. Restrict access to that file, Docker administration and rendered Compose output. Use separate credentials for each environment. Share temporary evaluator access privately and revoke it after review.
- Expose only the HTTPS portal. Restrict internal services, databases and broker interfaces. Use a trusted reverse proxy and verify secure session cookies.
- Enable public sample access only for authorized synthetic content. Restrict evaluation downloads to a controlled HTTPS origin and enforce network egress restrictions. Treat status URLs as confidential.
- Leave submission disabled unless specifically authorized. Use different internal and officer service keys. Reconcile uncertain remote outcomes before recovery.

See [architecture](ARCHITECTURE.md#security-and-privacy) for service boundaries and known limitations.
