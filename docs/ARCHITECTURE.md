# Architecture

How MibPulse works. What it does and why is in `PRD.md`.

**Status:** Draft, 2026-12-23. Items marked *(proposed)* need your confirmation.

## Frontend
React + TypeScript, built with Vite.

| Need | Library |
| --- | --- |
| Dashboard live data | Authenticated REST summary, refreshed by the browser every 30 seconds |
| Map editor and selection state | Zustand |
| Large tables (ONU, IPAM) | TanStack Table |
| Device and interface history graphs | Accessible SVG line charts; ECharts for future interactive and optical graphs |
| Weather and topology maps | HTML5 Canvas / SVG |

## Styling
Tailwind CSS v4 with dark-mode NOC colour tokens and Lucide icons.

## Backend
Django 5.2 LTS + Django REST Framework.

| Job | Runs on |
| --- | --- |
| REST API, admin, webhooks | Gunicorn |
| Scheduled jobs (sync, backups, conflict scans) | Celery + django-celery-beat |
| SNMP polling | Separate async Python service (`run_poller` management command) |
| Metric sample persistence | Separate Django service (`run_metric_writer` command) |
| Traps and informs | Async receiver on host UDP 162 (container UDP 1162) |
| Correlation and alert dispatch | Redis Streams consumers |
| Ping, traceroute and other diagnostics | Isolated diagnostic worker |
| NetFlow, IPFIX, sFlow, gNMI (later) | Python first, Go or Rust if load tests require it |

## Database
- **PostgreSQL 17**: inventory, users, alerts, IPAM and audit log.
  IP data uses native `CIDR` / `INET` types with GiST indexes.
- **TimescaleDB:** interface, resource and optical metrics, with compression and
  continuous aggregates. Raw samples are retained for 30 days and compressed
  after 7 days; hourly and daily aggregates are retained for 2 years.
- **PgBouncer:** transaction pooling for web and workers. Django disables
  server-side cursors in the PostgreSQL database configuration.
- **Redis 8.12.2**, as two instances:

| Instance | Holds | Policy |
| --- | --- | --- |
| Cache | Django cache, Channels layer | May evict |
| Durable | Celery broker and results, streams, correlation windows, rate limits | Never evicts, saved to disk |

## Authentication
- Django users with roles and permissions, checked on the server for every request.
- `UserRole` maps to explicit capabilities. DRF views deny access unless they
  declare a required capability. Site-scoped views also filter querysets to the
  user's explicitly assigned active sites; Super Admin is unrestricted.
- UI: secure session cookies with CSRF protection and a 30-minute idle timeout.
- Scripts and integrations: scoped, revocable API tokens.
- Optional, user-enrolled TOTP with one-time recovery codes. SSO (OIDC / SAML)
  is planned for a later release.
- Embeds: read-only, expiring tokens limited to one dashboard or map.
- Telegram: an optional isolated worker uses outbound long polling; private-chat
  account pairing uses a hashed, single-use 15-minute token. Alert delivery uses
  a retrying transactional outbox and active site-authorized recipients.

## Deployment
Docker Compose on our own server, with pinned image versions and health checks.

- The Compose stack includes PostgreSQL/TimescaleDB, PgBouncer, two Redis
  instances, Django/Gunicorn, the poller and metric-writer workers, and an
  Nginx frontend proxy.
- The backend image packages version-controlled discovery templates from
  `drivers/`; the root Docker ignore rules keep local secrets out of its context.
- The local Nginx HTTP port binds to loopback only. TLS termination and
  production-managed secrets remain prerequisites before a public deployment.
- Compose mounts local secret files for Django, PostgreSQL, PgBouncer and Redis;
  Django application logs are structured JSON.
- Background workers write database heartbeats every 15 seconds. The
  Super-Admin-only system-health API reports worker, database and Redis state;
  stale workers are unhealthy after 60 seconds. The public `/health/ready/`
  endpoint reveals only whole-application readiness (200/503), and an
  independently hosted monitor should check it over the public TLS ingress.
- Trap and flow receivers use host networking *(proposed)*, so device source
  addresses are kept.
- Only the diagnostic worker gets raw network permission.
- `scripts/mibpulse.sh` handles Linux setup, PostgreSQL/durable-Redis backups,
  fast-forward updates, code-only rollback, and status. Backups exclude secrets
  and are individually captured rather than cross-service atomic. State is
  tracked outside Git; database migrations are never implicitly reversed.

## Architecture

```
User (browser, TV wallboard)
  ↓ HTTPS API polling (30 s while visible)
Nginx
  ↓
Django API (Gunicorn)
  ↓
PgBouncer
  ↓
PostgreSQL + TimescaleDB ← Writers and alert correlation
                             ↑
                           Redis Streams
                             ↑
              Poller · Trap receiver · Flow collector
                             ↑
          Routers · Switches · Firewalls · OLTs · ONUs · UPS
```

### Dashboard summary
- `GET /api/dashboard/` requires `dashboard.view`. Device and alert sections are
  included only when the user also has the corresponding view capability and
  contain data scoped to the user's assigned active sites.
- Device counts include active devices at active sites. The latest `deviceUp`
  sample is considered current for 90 seconds; missing, stale, and unsupported
  values count as unknown, never online.
- The summary includes counts for open and acknowledged alerts plus the five
  most recently triggered active alerts. The browser refreshes every 30 seconds
  while visible and refreshes when the tab becomes visible again; it keeps the
  last successful summary on transient failures.

### Polling flow
```
Scheduler → Poller → SNMP client → Device
                    ↓ raw values
                  Redis Streams
                       ↓
     Writer (counter wrap/reset math, batch insert) → TimescaleDB
                       ↓
     Rules (thresholds, state changes) → Alert engine
```

### Trap and inform flow
- The standalone `trap-receiver` service listens on UDP 1162; Compose publishes
  host UDP 162 and preserves the device source address.
- It refreshes active-device credentials every 30 seconds by default. SNMPv1/v2c
  communities and SNMPv3 users are matched to the source address; v3 trap engine
  IDs are obtained from the device using its saved SNMP credentials.
- Authenticated notifications are rate-limited per device, validated for
  bounded OIDs, varbinds and payload size, and queued in a bounded in-memory
  queue before append to the durable `mibpulse:traps:raw` stream. Redis failure
  stops the service so Compose can restart it; shutdown drains pending writes
  with a five-second bound and logs any remainder.
- Bind `TRAP_BIND_ADDRESS` to a management-facing address and restrict UDP 162
  with the host firewall. Raw trap values remain untrusted data for consumers.

### Raw metrics stream
- Producers append validated numeric samples to the durable
  `mibpulse:metrics:raw` stream. Entries contain schema version, device and
  optional interface IDs, metric name, raw value, UTC observation time, and
  optional counter width and `sysUpTime`.
- The `run_metric_writer` consumer group persists bounded batches to the
  `metrics_sample` hypertable in a database transaction. It acknowledges and
  deletes stream entries only after the transaction succeeds; deterministic
  sample IDs make redelivery idempotent.
- Counter deltas use the declared 32- or 64-bit modulus. A wrap is counted only
  when the previous value is at least 75% of the modulus and the new value is
  at most 25%; a decreasing `sysUpTime` or other decrease is a reset and emits
  no delta.
- Raw samples are compressed after 7 days and deleted after 30 days.
  Continuous hourly and daily summaries are retained for 2 years.

### Device discovery
- Version-controlled JSON templates live in `drivers/device_templates/`.
- Match `sysObjectID.0` by the longest numeric OID prefix; the generic template
  provides standard IF-MIB columns for devices without a vendor-specific match.
- Each template declares `id`, `sysObjectIdPrefixes`, `fallback`, `vendor`,
  `model`, `deviceType` and `interfaceOids` (`index`, `name`, `description`,
  `alias`, `type`, `speed`, `highSpeed`, `physicalAddress`). OIDs are numeric;
  one prefix-free fallback template is required.
- Discovery parses and validates the full response before atomically saving
  device identity and upserting interfaces. Interfaces absent from a later
  result are retained; discovery does not delete inventory.
- Discovery runs in the collector layer, never in an API request.

### SNMP polling
- The standalone `poller` Compose service runs `python manage.py run_poller`;
  it does not run inside Gunicorn or Celery.
- It selects active devices at active sites, probes `sysUpTime.0`, and walks
  IF-MIB `ifOperStatus` every 30 seconds by default. It collects interface
  octets, errors and discards every 60 seconds and CPU, memory, and temperature
  every 300 seconds by default.
  `POLL_INTERVAL_SECONDS`, `POLL_TRAFFIC_INTERVAL_SECONDS`,
  `POLL_HARDWARE_INTERVAL_SECONDS` and `POLL_MAX_CONCURRENCY` configure the
  cadences and bounded parallelism.
- Poll cycles do not overlap or accumulate missed work. A device failure is
  logged without preventing other devices from being polled.
- Successful probes publish `deviceUp=1`; SNMP timeouts publish `deviceUp=0`.
  Known interfaces publish `ifOperStatus=1` when operationally up and `0` for
  known non-up states. Unknown or absent interfaces are not reported as down.
- Traffic counters prefer 64-bit `ifHCInOctets` and `ifHCOutOctets`, falling
  back per interface to 32-bit octet counters when needed. The poller also
  records 32-bit input/output errors and discards with `sysUpTime` for reset
  detection; counter deltas are computed by the metric writer.
- Optional HOST-RESOURCES-MIB rows provide average processor load and combined
  RAM utilization. ENTITY-SENSOR-MIB Celsius sensors are emitted individually
  in milli-degrees Celsius with their sensor index in the metric name. Missing
  or unsupported hardware MIB data produces no sample; it is never replaced
  with zero. Metric gauges may be signed to represent below-zero temperatures.
- The service has a device-egress network for SNMP requests and publishes
  samples to the durable Redis metric stream for persistence by the metric
  writer.

### Device and interface history
- Device overview and metric history APIs require `device.view` and scope
  results to the user's assigned active sites.
- History queries support 1-hour, 6-hour, and 24-hour ranges, return at most
  720 points per series, and omit unavailable samples rather than filling gaps.
- Interface octet charts use persisted counter deltas to calculate Mbps;
  errors and discards are shown as per-second rates. Device gauges include
  reachability, CPU, memory, and available temperature sensors.
- Device and interface pages use accessible SVG charts with range selectors
  and explicit loading, error, and no-history states. While a detail page is
  open, its history refreshes every 30 seconds without hiding existing charts.

### Alert rules and state history
- Alert rules are scoped to a site and can target that site, one device, or one
  interface. Each rule stores a metric identifier, comparison operator,
  threshold, duration, severity, enabled state and creator.
- The alert API restricts rule and alert reads to assigned active sites and
  requires `alert.manage` for rule changes. Rule changes and service-level
  alert transitions are written to the audit log.
- Alerts persist their severity and target, use open, acknowledged and resolved
  states, and keep append-only transition history. An active deduplication key
  prevents repeated open alerts for the same incident; a resolved incident can
  be raised again with the same key.
- The metric writer evaluates persisted poller samples in the same transaction
  before acknowledging the Redis batch. Device/interface down samples open
  alerts, and up samples must remain stable for 45 seconds before recovery
  resolves them. Threshold rules evaluate gauges and counter deltas for their
  configured duration; counter reset samples do not satisfy a rule, and a
  sample gap over 10 minutes restarts the duration window.
- `create_alert` and `transition_alert` are the transaction-safe entry points
  for alert producers and actions. They enqueue opened and resolved email
  notifications in the same database transaction. The `email-worker` claims
  outbox rows with leases, retries failures with exponential backoff, and
  exposes delivery status through the site-scoped alert API without returning
  recipient addresses or message bodies. Recipients are active users with
  `alert.view` access to the affected site, plus Super Admins. SMTP credentials
  are mounted only in the email worker. TASK-030 adds Telegram account pairing
  and an optional outbound-long-polling bot worker, with a separate transactional
  delivery outbox and no public webhook. TASK-031 adds a site-scoped,
  `alert.manage` acknowledgement action in the web app and verified private-chat
  Telegram callbacks. Sent Telegram message IDs are tracked internally so
  acknowledgement edits can be retried through the delivery outbox; chat and
  message IDs are never returned by alert APIs.

### Alert flow
```
State change or trap
  → 45 s correlation window (LOS vs. dying gasp, flapping)
  → Root-cause suppression (parent / child)
  → One alert, with affected clients
  → Telegram / email
  → Acknowledge → message updated, action audited
```

### Sync flow
```
Google Sheets + RADIUS (read only)
  → compare row hashes → quarantine bad or suspicious changes → PostgreSQL
```

## Folder Structure

```
mibpulse/
├── frontend/
│   └── src/
│       ├── app/            shell, routing
│       ├── components/     reusable UI
│       ├── features/       devices, alerts, olt, maps, ipam, ...
│       ├── services/       API and WebSocket calls
│       ├── lib/
│       ├── types/
│       └── utils/
├── backend/
│   ├── config/             Django settings, URLs
│   ├── apps/               accounts, audit, devices, metrics, alerts, olt,
│   │                       subscribers, topology, ipam, configs
│   ├── collectors/         poller, traps, flows
│   ├── workers/            writers, correlation, diagnostics
│   └── integrations/       telegram, email, sheets, radius
├── drivers/                vendor drivers and JSON device templates
├── deploy/                 Compose files, proxy config
├── scripts/                mibpulse.sh
└── tests/
    ├── unit/
    ├── integration/        simulated SNMP devices
    └── load/               1,000 devices
```

## Architectural Rules

### Layers
- UI components contain no business or database logic.
- The UI reaches the backend only through `src/services`.
- API views stay thin; business logic lives in each app's services.
- Only collectors, diagnostics and device actions talk to network devices.
- The SNMP client uses credentials from encrypted device records, supports v2c
  and v3, and bounds request timeouts, retries and walk sizes.
- Vendor differences go in driver files, not in `if vendor == ...` code.

### Security
- Every permission and site scope is checked on the server.
- Keep role-to-capability policy in the accounts permission layer; list queries
  must be restricted to assigned active sites, not just object-checked.
- Write audit events through `apps.audit.services.record_event`; audit records
  are immutable in the application and readable only by Super Admin.
- Device passwords, community strings and keys are encrypted; the encryption key
  comes from a mounted secret, not the database or source code.
- Secrets never appear in logs, errors or API responses.
- Device inventory APIs require `device.view` or `device.manage`; list and
  detail queries are restricted to assigned active sites (Super Admin can
  access all sites). Mutations require CSRF, explicit confirmation, and an
  audit entry. Responses report whether credentials are configured, never
  their encrypted or plaintext values.
- Never build a shell or CLI command by joining unchecked text.
- Treat SNMP strings, syslog text and traps as untrusted input.

### Reliability
- A slow or dead device never delays polling of others.
- Web requests never poll devices directly; they queue a job.
- A failed sync keeps the last good data.
- Store all times in UTC; show them in the user's time zone.
- MibPulse monitors its own services, and an outside check reports if the whole
  server is down *(proposed)*.

### Data
- Raw metrics are kept for a limited time and summarised for longer
  *(periods to be decided)*.
- Schema changes go through Django migrations, with a backup first.

## Open Points

- Server size: depends on port count, ONU count and history retention.
- Whether remote pollers are needed in an early release.
- OLT brands and models, which decide the first drivers.
