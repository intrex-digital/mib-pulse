# Architecture Decisions

Why MibPulse is built this way.

**Accepted** means it is in your specification or your answers. **Proposed** means
it was suggested during planning and needs your confirmation. Reasons and
trade-offs were written during planning.

Do not change a decision without approval. To change one, add a new ADR that
replaces it, and mark the old one "Replaced by ADR-xxx".

## ADR-001: Django and Django REST Framework for the backend
**Status:** Accepted (2026-12-23)

**Decision:** Use Django 5.2 LTS with Django REST Framework.

**Reason:** Python suits network automation, Django includes users, permissions
and migrations, and the long-term support release gets updates until April 2028.

## ADR-002: React, TypeScript and Vite for the frontend
**Status:** Accepted (2026-12-23)

**Decision:** Build a separate React single-page app with Vite, not Django templates.

**Reason:** Live graphs and a map editor need a rich interface.

**Trade-off:** Two languages and an API to maintain.

## ADR-003: PostgreSQL with TimescaleDB
**Status:** Accepted (2026-12-23)

**Decision:** Store records in PostgreSQL and metrics in TimescaleDB, with PgBouncer
for connection pooling.

**Reason:** One database system for both, with native IP address types for IPAM.

## ADR-004: PostgreSQL 17 or 18, not 19
**Status:** Proposed

**Decision:** Do not use PostgreSQL 19 yet.

**Reason:** No TimescaleDB release with PostgreSQL 19 support had been found on
2026-12-23. Check again when setting up the database.

## ADR-005: Redis or Valkey for cache, queues and streams
**Status:** Accepted (2026-12-23)

**Decision:** Use it for the Django cache, Celery, Channels and Redis Streams.

**Reason:** One well-known service covers all four.

## ADR-006: Two Redis instances
**Status:** Proposed

**Decision:** Run the cache and Channels layer apart from Celery and Streams.

**Reason:** Cache eviction must never drop queued jobs or traps. Database numbers
in one instance do not separate memory limits.

## ADR-007: A separate async service for SNMP polling
**Status:** Proposed

**Decision:** Poll with its own Python service. Celery runs scheduled jobs such as
sync and backup.

**Reason:** A constant, high-volume polling loop is easier to control and scale
this way.

**Trade-off:** One more service to run and monitor.

## ADR-008: Python first for high-volume collectors
**Status:** Accepted (2026-12-23)

**Decision:** Write collectors in Python. Use Go or Rust for flow or telemetry
collection only if needed.

**Reason:** One language keeps development simple until load tests show a limit.

## ADR-009: Declarative vendor drivers
**Status:** Accepted (2026-12-23)

**Decision:** Describe each OLT vendor in YAML or JSON files, with CLI fallback
through Netmiko, Paramiko or NETCONF.

**Reason:** A new vendor should not require changes to core code.

## ADR-010: Docker Compose on our own server
**Status:** Accepted (2026-12-23)

**Decision:** Deploy with Docker Compose and manage it with `scripts/mibpulse.sh`.

**Reason:** Repeatable setup, update and rollback without a cluster to operate.

**Trade-off:** A single server is a single point of failure.

## ADR-011: Host networking for trap and flow receivers
**Status:** Proposed

**Decision:** Run these receivers on the host network.

**Reason:** MibPulse needs each device's real source address.

**Trade-off:** These containers are less isolated.

## ADR-012: One organisation, no tenant isolation
**Status:** Proposed

**Decision:** Build for our own network only. Keep roles and site-level limits.

**Reason:** MibPulse is for our own network. Tenant isolation, which the
specification lists, would add work to every table and query.

**Trade-off:** Adding tenants later would be a large change.

## ADR-013: Monitoring and alerts first
**Status:** Proposed

**Decision:** The MVP covers devices, polling, alerts and one dashboard. OLT and
subscriber features come next.

**Reason:** OLT features depend on reliable polling and alerting.

## ADR-014: Session cookies for the web app
**Status:** Proposed

**Decision:** Use secure session cookies with CSRF protection in the UI. Scripts
use revocable API tokens.

**Reason:** It uses Django's built-in protection and keeps login tokens out of
browser storage.

## ADR-015: pytest and Vitest for testing
**Status:** Proposed

**Decision:** pytest for the backend, Vitest for the UI.

**Reason:** Both are widely used, and Vitest works directly with Vite.
