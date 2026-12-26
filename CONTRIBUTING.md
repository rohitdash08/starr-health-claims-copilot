# Contributing

Use the [setup and checks](README.md#local-setup) and review the [service boundaries](ARCHITECTURE.md).
Keep changes within the owning service and add regression cases with synthetic inputs.
Preserve the [evaluation contract](docs/EVALUATION_CONTRACT.md), Decimal calculations, provenance, historical decisions and independent fraud holds.

Run the six-service foundation checks sequentially. Document skipped integration checks and their dependencies.
Never trigger settlement from tests, evaluation or reassessment. Follow [security guidance](SECURITY.md) before sharing a change.
