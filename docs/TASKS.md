# Tasks

Do one task at a time, in order:

```
Pick task → Plan → Implement → Test → Review → Mark complete → Next task
```

A task is complete when it meets the Definition of Done in `RULES.md`. Split any
task that is too big to review in one sitting. Phases 1 to 5 make up the MVP.
Phases 6 to 9 are outlines: break them into smaller tasks when you reach them.

## Phase 1: Setup

Exit: the empty app starts with one command and CI passes.

- [x] TASK-001 Initialize the Git repository with the folder structure and rule files
- [x] TASK-002 Set up Django 5.2 and Django REST Framework
- [x] TASK-003 Set up React, Vite and TypeScript in strict mode
- [x] TASK-004 Configure Tailwind with the `DESIGN.md` colour tokens
- [x] TASK-005 Create the Docker Compose stack: PostgreSQL with TimescaleDB, PgBouncer, two Redis instances, proxy
- [x] TASK-006 Configure linting, pytest, Vitest and CI
- [x] TASK-007 Set up secrets from mounted files and structured logs

Backend tests and Django checks pass; Compose YAML and file-backed secret
wiring passed static validation. Docker is unavailable in the development
environment, so image builds and container startup were not tested.

## Phase 2: Login and access

Exit: each role sees and does only what it is allowed to.

- [x] TASK-008 Create the user model, login and logout with secure sessions
- [x] TASK-009 Add the five roles, sites and server-side permission checks
- [x] TASK-010 Add the audit log
- [x] TASK-011 Add TOTP two-step login
- [x] TASK-012 Build the app shell: top bar, sidebar, themes and shared states
- [x] TASK-013 Build the login and user management screens
- [x] TASK-014 Test permissions for every role

TASK-009 implements the accepted role capability matrix and explicit site
assignments. DRF permissions fail closed unless a view declares its required
capability; site-scoped views must also scope querysets to assigned active sites.
TASK-014 tests each role/capability pair through DRF, including inactive users,
and verifies role access to session/user-management APIs, admin, audit, and
site-scoped queries. Feature-specific endpoint coverage remains with the tasks
that implement those endpoints.

TASK-010 records successful login/logout and user/site administration events.
Audit events are immutable through the application and viewable only by Super
Admin. Future mutation services must record events with
`apps.audit.services.record_event`; device events will be added with device
management.

TASK-011 provides optional TOTP enrollment for every role, a time-limited
password-login challenge, one-time recovery codes, and encrypted authenticator
secrets. Users who enable TOTP must complete a second factor at app and Django
admin login.

TASK-012 provides the responsive app header and collapsible navigation, a
system-aware light/dark theme switch, and reusable loading, empty, error,
success, and connection-lost states.

TASK-013 adds the password and optional TOTP/recovery-code login flow, session
gate, account menu/logout, and Super-Admin-only user management screens. The
session and user-management APIs enforce authentication, capability checks,
CSRF on mutations, active-site assignment validation, password policy, and
auditing; responses exclude passwords and TOTP secrets.

TASK-015 adds device and interface inventory tables linked to the existing
accounts Site table. SNMPv2c/v3 community, authentication, and privacy secrets
are encrypted at rest with a separate mounted Fernet key; no device API or
polling behavior is added yet.

## Phase 3: Devices and polling

Exit: a test device appears with status and live traffic graphs.

- [x] TASK-015 Create device, interface and site tables, with encrypted credentials
- [x] TASK-016 Build device add, edit and list
- [x] TASK-017 Build the SNMP client for v2c and v3, tested against simulated devices
- [x] TASK-018 Discover device type and interfaces using sysObjectID and device templates
- [x] TASK-019 Build the polling scheduler and poller service
- [x] TASK-020 Add the Redis Streams writer with counter wrap and reset math
- [x] TASK-021 Create metric hypertables, retention and compression
- [x] TASK-022 Collect device and interface up/down
- [x] TASK-023 Collect interface traffic, errors and discards
- [x] TASK-024 Collect CPU, memory and temperature
- [x] TASK-025 Build device and interface pages with history graphs
- [x] TASK-026 Receive SNMP traps

TASK-017 adds a read-only asynchronous SNMP client for saved devices. It supports
SNMPv2c and SNMPv3, including authPriv, numeric-OID GET and bounded walks,
timeouts and retry limits. Tests use loopback-only simulated agents and verify
that timeouts and rejected credentials do not expose secrets; no real device is
contacted.

TASK-018 matches `sysObjectID.0` against the longest prefix in version-controlled
JSON templates, with a generic IF-MIB fallback for unknown devices. Discovery
validates identity and interface data before atomically saving metadata and
upserting interfaces; it does not delete interfaces absent from a response.
Discovery is a collector operation, not a synchronous web request.

TASK-019 adds a standalone asyncio poller service. It loads active devices at
active sites and probes `sysUpTime.0` on a configurable cadence (30 seconds by
default), with bounded concurrency, non-overlapping cycles, per-device failure
isolation, structured logs and graceful shutdown.

TASK-020 adds a validated producer for the durable Redis stream
`mibpulse:metrics:raw` and reusable 32-/64-bit counter delta math. A boundary
wrap produces a delta; reboot/reset samples produce no delta.

TASK-021 creates a Timescale hypertable for raw numeric samples and a batched
Redis Streams consumer. Entries are acknowledged and removed only after the
database transaction commits; deterministic IDs make re-delivery safe. Raw
samples are compressed after 7 days and retained for 30 days; hourly and daily
continuous aggregates are retained for 2 years.

TASK-022 publishes `deviceUp` samples from successful or timed-out `sysUpTime.0`
probes and `ifOperStatus` samples for known interfaces using IF-MIB. Status
values are numeric (`1` up, `0` down); unknown or unobserved interfaces do not
produce a down sample. The poller publishes status samples to the existing
durable Redis stream for persistence by the metric writer.

TASK-023 collects interface traffic octets, errors and discards every 60 seconds
by default while status remains on the 30-second cadence. It prefers 64-bit
`ifHCInOctets`/`ifHCOutOctets` and falls back per interface to 32-bit octets.
All counters include the device `sysUpTime` so the metric writer can distinguish
resets from valid 32-/64-bit wraps.

TASK-024 collects average processor load and combined RAM utilization from
HOST-RESOURCES-MIB, and per-sensor Celsius readings from ENTITY-SENSOR-MIB
where exposed. Hardware samples run every 300 seconds by default. Sensor
precision and SI scale are normalized to milli-degrees Celsius; signed gauges
are supported so negative readings remain accurate. Missing or unsupported
MIB data remains absent rather than being recorded as zero.

TASK-025 adds site-scoped device overview and bounded history APIs, plus
device/interface detail pages. History supports 1-hour, 6-hour, and 24-hour
ranges; traffic uses persisted counter deltas to graph Mbps, while errors and
discards graph per-second rates. Missing samples remain gaps, not zeroes.

TASK-026 adds a separate asyncio UDP receiver for SNMPv1/v2c traps and
authenticated SNMPv3 traps/informs. It refreshes saved device credentials,
checks authenticated principal and source address, bounds notification size,
rate and pending queue, then appends accepted notifications to the durable
`mibpulse:traps:raw` Redis stream. SNMPv3 trap authentication uses each device's
engine ID read through its saved SNMP credentials; informs use the receiver's
engine ID. Compose maps host UDP 162 to the non-root service's UDP 1162 listener;
restrict the published host port to management networks.

## Phase 4: Alerts

Exit: a disconnected test link raises one alert within 2 minutes.

- [x] TASK-027 Create alert rules, alert states and history
- [x] TASK-028 Raise and resolve alerts for up/down and thresholds, without repeats while a link flaps
- [x] TASK-029 Send email alerts
- [x] TASK-030 Send Telegram alerts and link Telegram accounts to users
- [x] TASK-031 Add acknowledge in the web app and in Telegram
- [x] TASK-032 Build the alert list screen

The optional Telegram bot worker uses outbound long polling, so the private,
loopback-only deployment needs no public webhook endpoint. TASK-031 can use the
same worker for Telegram acknowledgments.

TASK-027 adds audited, site-scoped alert rule management for metric thresholds,
with optional device/interface targets and bounded evaluation duration. Alert
records have open, acknowledged and resolved states, an active-alert
deduplication constraint, and append-only transition history. Capability-gated
APIs expose rules, alerts and history; transaction-safe service functions
create alerts and record state transitions. Triggering and resolving alerts from
polled events is TASK-028.

TASK-028 evaluates persisted poller samples in the metric-writer transaction.
Device/interface down samples open deduplicated alerts; recovery must remain
stable for 45 seconds before resolution, preventing repeated alerts during link
flaps. Enabled threshold rules track per-target condition duration, use counter
deltas rather than raw counters, ignore reset samples, restart their duration
after a 10-minute observation gap, and resolve when the condition clears.
TASK-029 writes opened and resolved notifications to a transactional email
outbox. The `email-worker` sends to active users who can view alerts at the
affected site, plus Super Admins, retries temporary failures with exponential
backoff, and exposes delivery state without exposing recipient addresses.
TASK-030 adds a private-chat pairing flow with hashed, single-use 15-minute
tokens; users can link or unlink Telegram from the account menu. The optional
`telegram-bot` worker long-polls Telegram, queues escaped opened/resolved alert
messages only for active linked alert viewers at the affected site (plus Super
Admins), and retries failures through a transactional outbox. Configure the bot
username and the file-backed token secret to enable Telegram delivery.
TASK-031 adds a site-scoped `alert.manage` acknowledgement endpoint and a
focused open-alert view in the web app. Telegram opening messages include an
acknowledgement button; callback actions are accepted only from the linked
active private-chat user with alert-management access to that exact sent alert.
Acknowledgements are audited and enqueue Telegram message edits for currently
linked recipients. TASK-032 adds alert status filters, an all-alerts view, and
per-alert transition history in the web app. TASK-033 adds the authenticated,
site-scoped dashboard summary and a responsive health/active-alert view. The
browser refreshes it every 30 seconds while visible and immediately on return to
the tab; device states without a sample in the last 90 seconds are shown as
unknown. Failed refreshes keep the last successful summary visible.

## Phase 5: Dashboard and release

Exit: all MVP success criteria in `PRD.md` are met.

- [x] TASK-033 Build the dashboard with live updates
- [x] TASK-034 Monitor MibPulse's own services and add an outside server check
- [x] TASK-035 Write `scripts/mibpulse.sh`: setup, backup, update, rollback and status
- [x] TASK-036 Test restoring from a backup
- [x] TASK-037 Load test polling and alerts with 1,000 devices
- [x] TASK-038 Run a security review and fix findings
- [ ] TASK-039 Pilot on a few real devices, then release the MVP

TASK-034 adds 15-second worker heartbeats with a 60-second stale threshold,
Compose health checks for background workers, and a Super-Admin-only system
health view for workers, PostgreSQL and both Redis instances. The anonymous
`/health/ready/` route reports only 200/503 for independent monitoring, and
`scripts/check_external.sh` provides a generic HTTPS check for an external
scheduler. Configure a public TLS ingress and monitor notifications outside
this loopback-only Compose stack.

TASK-035 adds Linux Compose operations for idempotent setup, protected
PostgreSQL and durable Redis backups, fast-forward-only updates, code-only
rollback, and deployment status. Missing secrets are never regenerated when
data volumes already exist; an operation lock prevents overlapping changes.
Backups exclude secrets and are not cross-service atomic. Migration changes
must remain compatible with the prior application revision because rollback
does not restore data or reverse migrations.

TASK-036 exercises the real backup command against disposable PostgreSQL and
Redis containers, restores both artifacts into fresh containers, verifies a
database row, Redis key and checksums, and removes only the test containers.
The test does not mount or modify the application data volumes.

TASK-037 adds a disposable 1,000-device polling harness that drives repeated
cycles through the poll scheduler, Redis-stream writer/consumer, alert
evaluator, and email/Telegram workers with mocked senders. Poll results are
synthetic. The direct smoke test uses an in-memory stream; the Docker wrapper
uses disposable TimescaleDB and Redis services. Its default profile checks
three cycles; the documented 24-hour soak and two-minute alert acceptance
remain unchecked. The user asked to stop the 24-hour run early and proceed;
the smoke and 65-second real-service timed validation passed, but no
24-hour reliability claim is made.

TASK-038 completed a read-only review of the repository and current changes.
The reviewer reported no substantiated vulnerabilities; no fixes were
required.

TASK-039 starts with a read-only 10-device lab pilot spanning multiple vendors
and SNMPv2c/v3. The approved device list, target addresses, and polling window
are still required before any live polling. Follow `PILOT.md`; the MVP release
remains blocked until all documented release gates, including the 24-hour
load test, are verified.

## Phase 6: OLT and subscribers

Needs OLT brands, models, firmware versions and the ONU count.

- [ ] TASK-040 Define the OLT driver format and build the first driver
- [ ] TASK-041 Collect ONU status and optical levels
- [ ] TASK-042 Sync Google Sheets and RADIUS with quarantine for bad rows
- [ ] TASK-043 Group LOS and dying-gasp faults
- [ ] TASK-044 Complete the Telegram bot with client details by role
- [ ] TASK-045 Add drivers for the other OLT vendors, one at a time

## Phase 7: Topology and maps

- [ ] TASK-046 Discover neighbours with LLDP and CDP
- [ ] TASK-047 Build the weather map and map editor
- [ ] TASK-048 Suppress downstream alerts using parent and child links

## Phase 8: IPAM and configuration

- [ ] TASK-049 Build the IPv4 and IPv6 inventory with conflict checks
- [ ] TASK-050 Back up device configurations and show changes

## Phase 9: Advanced features

- [ ] TASK-051 Add flow analytics
- [ ] TASK-052 Add gNMI and NETCONF
- [ ] TASK-053 Add BGP and RPKI monitoring
- [ ] TASK-054 Add diagnostics, DNS and mail checks
- [ ] TASK-055 Add baselines and approved remediation actions
- [ ] TASK-056 Plan the remaining `PRD.md` features, including SNMP v1 and SSO
