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

## ADR-004: PostgreSQL 17 with TimescaleDB
**Status:** Accepted (2026-12-23)

**Decision:** Use PostgreSQL 17 with the pinned TimescaleDB image.

**Reason:** PostgreSQL 17 is supported by the selected TimescaleDB release.
Revisit the major version when upgrading TimescaleDB.

## ADR-005: Redis 8 for cache, queues and streams
**Status:** Accepted (2026-12-23)

**Decision:** Use Redis 8.12.2 for the Django cache, Celery, Channels and Redis
Streams.

**Reason:** The user selected Redis rather than Valkey. Redis 8 is
tri-licensed (RSALv2, SSPLv1 or AGPLv3); review the applicable license before
redistribution or commercial deployment.

## ADR-006: Two Redis instances
**Status:** Accepted (2026-12-23)

**Decision:** Run cache/Channels separately from Celery and Streams. The cache
instance is bounded, evicting and non-persistent; the durable instance uses AOF
and `noeviction`.

**Reason:** Cache eviction must never drop queued jobs or traps. Database numbers
in one instance do not separate memory limits.

## ADR-007: A separate async service for SNMP polling
**Status:** Accepted (2026-12-24)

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
**Status:** Accepted (2026-12-24)

**Decision:** Use Django session cookies with CSRF protection and a 30-minute
idle timeout. Web login accepts a username or unique email address. Scripts use
revocable API tokens.

**Reason:** It uses Django's built-in protection and keeps login tokens out of
browser storage.

## ADR-015: pytest and Vitest for testing
**Status:** Accepted (2026-12-23)

**Decision:** Use pytest with pytest-django for the backend and Vitest for the
frontend. Ruff handles Python linting/formatting; Biome handles frontend
linting/formatting.

**Reason:** pytest-django integrates with Django's test client and database
settings. Vitest integrates with Vite and supports the existing TypeScript
version. Both toolchains run locally and in GitHub Actions.

## ADR-016: Nginx local HTTP proxy for the initial Compose stack
**Status:** Accepted (2026-12-23)

**Decision:** Use Nginx to serve the frontend and route Django API/admin requests.
Bind its HTTP port to loopback only for local development.

**Reason:** The user selected Nginx and loopback-only HTTP. This stack is not
production-ready; a public deployment requires TLS and production-managed
secrets.

## ADR-017: Mounted secrets and JSON application logs
**Status:** Accepted (2026-12-23)

**Decision:** Load Django and Compose service secrets from read-only mounted
files, retaining direct environment values only as a local-development
fallback. Emit Django logs as JSON using the Python standard library.

**Reason:** File-backed secrets are not embedded in Compose environment values
or images. Standard-library logging avoids another runtime dependency and gives
CI and operators consistent structured events.

## ADR-018: Explicit role capabilities and site assignments
**Status:** Accepted (2026-12-24)

**Decision:** Use five roles with explicit server-side capability sets. Super
Admin has all capabilities and unrestricted site access; all other roles can
access only explicitly assigned active sites. Unassigned users have no
site-scoped access. DRF views without a declared capability are denied.

**Reason:** Least-privilege defaults and explicit site assignment make
authorization enforceable independently of the frontend. List queries must be
site-filtered in addition to object-level permission checks.

## ADR-019: Append-only audit events
**Status:** Accepted (2026-12-24)

**Decision:** Store audit events as immutable records with timestamp, actor and
target snapshots, action, and structured details. Only Super Admin can inspect
events. Authentication and user/site administration are audited; other
mutation services must write through `apps.audit.services.record_event`.

**Reason:** Snapshot identities remain meaningful after a user or target is
deleted. Application-level immutability and avoiding secrets in event details
protect the audit trail.

## ADR-020: Optional TOTP with recovery codes
**Status:** Accepted (2026-12-24)

**Decision:** Let users of any role opt into TOTP. Once enabled, require a valid
time-based code or an unused recovery code after password authentication in the
app and Django admin.

Encrypt authenticator secrets with the separately mounted
`TOTP_ENCRYPTION_KEY`; store recovery codes only as hashes.

**Reason:** Optional enrollment matches the user's policy choice while
strengthening accounts that opt in. Recovery codes support account access when
an authenticator is unavailable without storing reusable plaintext codes.

## ADR-021: Metric retention and rollups
**Status:** Accepted (2026-12-24)

**Decision:** Retain full-resolution metric samples for 30 days and compress
them after 7 days. Keep hourly and daily continuous aggregates for 2 years.

**Reason:** Recent raw data supports troubleshooting while compact rollups keep
longer-term trends available without retaining every sample.
