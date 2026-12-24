# MibPulse

Network monitoring for Intrex Digital Hub, built around SNMP telemetry, useful
alerts, and operational visibility.

## Project status

The repository scaffold, Django and React foundations, and local Compose stack
are in place. Product features are not yet implemented; work is tracked in
[docs/TASKS.md](docs/TASKS.md).

## Project guidance

- Start with [docs/MEMORY.md](docs/MEMORY.md) for current status.
- Follow [docs/RULES.md](docs/RULES.md) and [docs/SECURITY.md](docs/SECURITY.md).
- Treat decisions and requirements marked **proposed** as unconfirmed.
- See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the planned structure.
- See [backend/README.md](backend/README.md) to run the Django backend locally.
- See [frontend/README.md](frontend/README.md) to run the React frontend locally.
- See [deploy/README.md](deploy/README.md) for the loopback-only local Compose stack.

## Planned components

- `frontend/`: React, TypeScript, and Vite application
- `backend/`: Django REST API and supporting services
- `drivers/`: declarative network-device drivers
- `deploy/` and `scripts/`: deployment configuration and operations
- `tests/`: unit, integration, and load tests
