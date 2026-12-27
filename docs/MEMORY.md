# Project Memory

The current state of MibPulse. Permanent decisions are in `DECISIONS.md`.

**Last updated:** 2026-12-26

## Current Status

Planning documents, the repository scaffold, Django and React foundations, and
the local Docker Compose stack are in place. Mounted local secrets and
structured JSON logging are configured. The frontend uses Vite, strict
TypeScript, and Tailwind CSS v4 with the design palette; product features have
started with secure session authentication and the initial role and site
authorization layer, plus an append-only audit log for authentication and
account/site administration. Users can opt into TOTP, with encrypted
authenticator secrets and one-time recovery codes. The frontend now has a
responsive app shell, login and optional TOTP flow, account controls, and
Super-Admin-only user management. The full role/capability matrix is exercised
through DRF for active and inactive users, with site scope and management
surfaces checked across all five roles. Device and interface inventory now
references the existing Site table, with SNMP credentials encrypted using a
separate mounted key. Device list, create, and edit are now available through
audited, capability-checked, site-scoped APIs and the React inventory screen.
A read-only asynchronous SNMP client now supports v2c and v3 polling primitives
with bounded requests. Discovery uses sysObjectID-matched JSON templates, a
generic IF-MIB fallback, and atomic metadata/interface persistence.
The standalone async poller probes device reachability and IF-MIB interface
operational status every 30 seconds by default, traffic octets/errors/discards
every 60 seconds, and CPU, memory, and temperature every 300 seconds.
Traffic prefers 64-bit counters with per-interface 32-bit octet fallback.
HOST-RESOURCES-MIB CPU/RAM and ENTITY-SENSOR-MIB Celsius samples publish when
available; signed gauges preserve negative temperatures. Unknown or unobserved
interfaces are not reported as down. TASK-021 adds TimescaleDB storage and a
batched Redis consumer that acknowledges stream entries only after database
persistence. Raw samples are compressed after 7 days and retained for 30 days;
hourly and daily rollups are retained for 2 years. Device and interface pages
now show site-scoped inventory and sampled history graphs using stored counter
deltas; open detail pages refresh their history every 30 seconds without hiding
existing charts. Regressions cover counter reset/wrap graph rates, credential
redaction, duplicate management addresses, slow-device isolation, and unknown
states when history is absent. TASK-027 adds audited site-scoped threshold
rules, alert records with open/acknowledged/resolved states, idempotent active
deduplication, and append-only history. Rule, alert and history APIs enforce
site scope and alert capabilities. TASK-028 evaluates persisted poller metrics
for device/interface status and threshold rules before acknowledging the stream
batch, with stable-recovery debounce for link flaps. TASK-029 adds a
transactional opened/resolved email outbox, a lease-based retry worker, scoped
recipients, and delivery status in the alert API. TASK-030 adds Telegram
account pairing and a retrying alert-delivery outbox. TASK-031 adds audited,
site-scoped alert acknowledgements in the web app and Telegram; callbacks
require a linked active alert manager in the originating private chat, and
edits to delivered messages use the retryable outbox. TASK-032 adds web filters
for open, acknowledged, resolved and all alerts, plus an on-demand history
timeline with loading, retry and empty states.
TASK-033 adds a site-scoped dashboard summary API and a responsive network
health/active-alert dashboard. It refreshes every 30 seconds while visible,
marks device status unknown after 90 seconds without a sample, and preserves
the last successful view when the API is unreachable.
TASK-034 adds 15-second heartbeats with a 60-second stale threshold for
background workers, a Super-Admin-only system health view covering workers,
PostgreSQL and Redis, Compose worker health checks, a minimal readiness route,
and an HTTPS probe intended to run from an independent host. TASK-035 adds
Linux Compose setup, protected PostgreSQL and durable Redis backups,
fast-forward-only updates, code-only rollback, and deployment status. It
refuses to generate replacement secrets when data volumes exist, serializes
mutations with an operation lock, and documents that backups exclude secrets
and are not cross-service atomic; rollback does not reverse migrations.
TASK-037 now has a Docker wrapper for isolated TimescaleDB and Redis services,
plus a 1,000-device poll/alert harness with mocked SNMP results and
email/Telegram senders. A 65-second real-service timed run completed three
30-second cycles, persisted and acknowledged 3,000 samples, had a maximum
cycle duration of 8.3 seconds, and completed mocked alert delivery in 7.8
seconds. The full 24-hour soak and acceptance criteria remain unverified.
The user asked to stop the 24-hour Docker-backed soak early and proceed; its
disposable containers, volumes, and network were removed. The 24-hour and
two-minute-under-24-hour acceptance criteria remain unchecked, and no
24-hour reliability claim is made.

## Completed

- `PRD.md`, `ARCHITECTURE.md`, `DESIGN.md`
- `RULES.md` and Cursor rule files
- `TASKS.md`, `DECISIONS.md`, `TEST_PLAN.md`, `SECURITY.md`
- TASK-001: repository folders, Cursor rules, `.gitignore`, and project README
- TASK-002: Django project, pinned Django REST Framework dependencies, and secure
  development settings
- TASK-003: React/Vite frontend with strict TypeScript and pinned dependencies
- TASK-004: Tailwind CSS v4 integration with light/dark design color tokens
- TASK-005: local Compose stack with TimescaleDB/PostgreSQL, PgBouncer, two
  Redis instances, Django/Gunicorn, and an Nginx proxy bound to loopback
- TASK-006: Ruff/pytest backend tooling, Biome/Vitest frontend tooling, and
  separate backend/frontend GitHub Actions jobs
- TASK-007: file-backed Compose secrets, Django secret-file loading, and
  structured JSON application logs with redaction of sensitive context fields
- TASK-008: custom username/email user model, CSRF-protected session login and
  logout, 30-minute idle sessions, and database-backed failed-login lockout
- TASK-009: five roles with server-side capability checks, Site model and
  explicit assignments, site-scoped permission helpers, and restricted Django
  admin management
- TASK-010: append-only audit events, successful login/logout and user/site
  administration recording, sensitive detail-key rejection, and Super-Admin-only
  read-only audit access
- TASK-011: optional TOTP enrollment, second-factor challenges in the app and
  Django admin, encrypted secrets, one-time recovery codes, and rate limiting
- TASK-012: responsive shell navigation, system-aware light/dark themes, and
  accessible shared UI states
- TASK-013: login and session gate, account logout, capability-gated user
  management screens, and audited user/session APIs with CSRF and password
  validation
- TASK-014: DRF permission matrix for every role and capability, including
  inactive accounts, plus per-role session, user-management, admin, audit, and
  site-scope checks
- TASK-015: device and interface inventory models, site constraints, encrypted
  SNMP credential storage, and a separate mounted encryption key
- TASK-016: site-scoped device list/create/edit APIs, encrypted credential
  writes with secret-free responses, audit events, and the React inventory UI
- TASK-017: asynchronous SNMPv2c/v3 GET and bounded-walk client using encrypted
  device credentials, tested against loopback-only simulated agents
- TASK-018: sysObjectID template matching, generic IF-MIB interface discovery,
  and atomic device/interface persistence
- TASK-019: standalone asyncio poller service with scheduled, bounded-concurrency
  SNMP reachability probes and per-device failure isolation
- TASK-020: validated Redis raw-metric stream producer and tested counter
  wrap/reset delta calculation
- TASK-021: TimescaleDB metric hypertable, raw retention/columnstore policies,
  hourly and daily continuous aggregates, and an idempotent Redis consumer
- TASK-022: device reachability and IF-MIB interface up/down collection through
  the poller and durable metrics stream
- TASK-023: interface traffic octets, errors and discards collected at a
  configurable 60-second default cadence
- TASK-024: CPU load, RAM utilization and normalized ENTITY-SENSOR-MIB
  temperatures collected every 300 seconds
- TASK-025: site-scoped device/interface pages and bounded history APIs with
  SVG charts for status, traffic, errors, discards and available hardware data
- TASK-026: standalone authenticated SNMP notification receiver with source
  validation, per-device rate limits, bounded queue and durable Redis stream
- TASK-027: site-scoped alert rule management, active alert records, audited
  state transitions and immutable history APIs
- TASK-028: persisted metric evaluation for device/interface status and
  threshold alerts, sustained-duration checks and flap-safe recovery
- TASK-029: transactional alert email outbox, site-authorized recipients,
  SMTP worker retries, and site-scoped delivery status
- TASK-030: private Telegram account pairing, outbound polling and retryable
  alert delivery to authorized linked users
- TASK-031: audited web acknowledgements, Telegram callback authorization, and
  retryable edits to sent Telegram alert messages
- TASK-032: site-scoped alert lists with status filters, an all-alert view, and
  per-alert transition history in the React screen
- TASK-033: site-scoped live dashboard counts, recent active alerts, and a
  responsive React screen with 30-second refresh and connection-loss handling
- TASK-034: background-worker heartbeats and container health checks,
  Super-Admin service health visibility, a minimal readiness endpoint, and an
  independently scheduled HTTPS check script
- TASK-035: Linux setup, protected PostgreSQL/Redis backups, fast-forward
  updates, code-only rollback, deployment status, and serialized operations
- TASK-036: disposable-container backup/restore round-trip for PostgreSQL and
  durable Redis, including checksum verification and isolated cleanup
- TASK-037: 1,000-device polling harness with disposable TimescaleDB/Redis,
  verified by smoke and 65-second timed runs; the 24-hour soak was waived by
  the user and its test-plan criteria remain unchecked
- TASK-038: read-only security review; no substantiated vulnerabilities found

## Current Task

TASK-039: pilot on a few real devices, then release the MVP.

The pilot runbook is in `PILOT.md` for a 10-device, multi-vendor lab across
SNMPv2c/v3. Live polling is blocked pending the exact device/model list,
approved lab addresses or inventory reference, and a start/end window with
timezone. The user selected all documented release gates, so the 24-hour
load-test criterion is required despite the earlier request to skip it.

## Known Issues and Open Points

Needed before or during the MVP:

- Several decisions in `DECISIONS.md` are still Proposed.
- Other items marked *(proposed)* in the documents are not confirmed.
- Telegram bot credentials and outbound network access for live Bot API delivery.
- Who may see client details in Telegram groups.
- Server size is not estimated.
- Target date for the first release.
- The existing local SQLite database has migrations from Django's original
  user model. Keep it untouched and set `SQLITE_DB_PATH` to a fresh database
  before using the custom user model.

Needed for OLT work (Phase 6):

- OLT brands, models and firmware versions, in priority order.
- Number of ONUs, and whether they count in the 500 to 1,000 devices.

Needed later:

- Whether the Looking Glass will be public.

## Next Step

1. Obtain the approved 10-device inventory and polling window, then run the
   read-only pilot and collect redacted evidence.

TASK-034 passed the full backend suite (367 tests) and frontend suite (43
tests), Python and TypeScript checks, and a Docker rebuild. The local stack is
healthy and serves the app and `/health/ready/` at
`http://127.0.0.1:8080`. External alerting still requires a separately hosted
scheduler and public TLS ingress.

## How to Update This File

After each task: mark it in `TASKS.md`, then update the status, completed list,
current task, known issues and next step here. Replace outdated text instead of
adding a diary.
