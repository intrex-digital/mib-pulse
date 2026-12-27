# Test Plan

What "working" means for MibPulse. A feature works when its checks pass. Targets
come from `PRD.md` and are still *(proposed)*.

## How to Test

- **Automated tests:** run on every change, using simulated SNMP devices.
- **CI:** GitHub Actions runs Ruff, pytest, Biome, Vitest, Django checks, and the
  frontend TypeScript/production build.
- **Secret/log checks:** pytest verifies mounted-file precedence and JSON log
  serialization/redaction.
- **Local commands:** see `backend/README.md` and `frontend/README.md`.
- **Lab tests:** real devices that are safe to unplug and reboot. Never test device
  changes on the production network.
- **TASK-039 pilot:** use the [lab pilot procedure](./PILOT.md); live polling
  requires an approved target list and an explicit, timezone-qualified window.
- **Load test:** 1,000 simulated devices, including some slow and dead ones.
- Use made-up client data.
- Record each run with date, build and failures.

## Login and Access

- [x] The app shell has keyboard-accessible navigation, mobile menu and sidebar
  collapse controls
- [x] The theme switch follows system preference and persists a user choice
- [x] Shared loading, empty, error, success and connection-lost states provide
  accessible feedback and relevant retry or action controls
- [x] A user can log in and log out
- [x] The app shows password login to anonymous users, completes optional TOTP
  or recovery-code challenges, and returns signed-out users to login
- [x] Super Admin can list, create, edit, deactivate, and change passwords for
  user accounts, including roles and site assignments
- [x] User-management writes enforce CSRF and server-side capability checks,
  reject inactive site assignments, and never return passwords or TOTP secrets
- [x] Invalid credentials show an error without saying which part was wrong
- [x] Repeated failed logins are limited
- [x] Each role has only its declared capabilities; DRF views without a
  capability declaration are denied
- [x] Site permissions and queryset scoping enforce assigned active sites;
  unassigned users have no site-scoped access
- [ ] Logged-out users cannot reach any page or API, except the login
- [x] A wrong or reused TOTP code is refused
- [x] TOTP cannot be bypassed through Django admin login
- [x] TOTP enrollment is optional, encrypted at rest, and recovery codes are
  single-use
- [x] Repeated TOTP failures are rate-limited
- [x] Every role/capability pair is enforced through DRF, including inactive
  users; session and user-management APIs expose only role-appropriate access
- [x] A user limited to one site cannot see or change another site's devices
- [ ] A suspended user's sessions and tokens stop working
- [x] Successful login/logout and user, role, and site administration appear in
  the audit log
- [x] Device changes appear in the audit log

The TASK-014 matrix tests every role/capability combination through DRF and
checks session, user-management, admin, audit, and site-scoping access. Device
inventory list, create, edit, and deactivation behavior is tested through DRF;
polling and device-communication behavior remain pending.

## Devices and Discovery

- [x] SNMP community, authentication, and privacy secrets are encrypted at rest
  with a separate mounted key; missing or incorrect keys fail explicitly
- [x] SNMPv2c and SNMPv3 authPriv GETs and bounded walks work against simulated
  loopback devices; unresponsive devices and rejected v2c credentials produce
  sanitized timeout errors
- [x] A v2c device and a v3 (authPriv) device can be added
- [x] Wrong v2c community strings and unresponsive targets return clear,
  sanitized errors
- [x] A duplicate device is refused
- [x] Device deactivation requires management access and CSRF, is audited, and
  preserves the device and interface records for history and reactivation
- [x] Device type and interfaces are discovered from sysObjectID and template
  OIDs; unknown types use the generic IF-MIB template
- [x] Device detail shows discovered interfaces, and interface pages show
  status and history without exposing devices outside the user's assigned sites
- [x] Device/interface history APIs validate time ranges, calculate rates from
  counter deltas, omit absent samples, and limit returned graph points
- [ ] A new device shows traffic within 5 minutes
- [ ] Saved credentials never appear in the UI, API, logs or errors

## Polling and Graphs

- [x] Scheduler selects active devices at active sites and isolates poll failures
- [x] Poll concurrency is bounded; an overrun does not overlap or catch up
- [x] Raw Redis samples have a versioned schema and UTC timestamps
- [x] 32-/64-bit boundary wraps produce deltas; reboot and reset samples do not
- [x] Stream batches persist before acknowledgement and are idempotent on replay
- [x] Device and known interface up/down status is collected; timed-out devices
  report down without fabricating interface observations
- [x] Interface octet counters prefer 64-bit data, fall back to 32-bit, and
  error/discard counters include uptime for reset-aware deltas
- [ ] Timescale hypertable, compression, retention and aggregate policies verified
  against the pinned PostgreSQL/TimescaleDB container
- [x] Up/down is polled every 30 s
- [x] Traffic, errors and discards are polled every 60 s
- [x] CPU and RAM are collected where HOST-RESOURCES-MIB provides them, and
  operational Celsius sensors are normalized with their reported scale and
  precision; absent optional MIBs do not create zero-valued samples
- [ ] Traffic matches the device's own counters closely
- [x] Persisted traffic graphs have no false spike after a wrap or device reboot
- [x] A slow or dead device does not delay other devices
- [x] Missing data shows as a gap and Unknown, never as zero or Up
- [x] Device and interface pages show accessible history charts, range
  selection, and honest loading, error, and no-history states
- [x] SNMPv2c traps and authenticated SNMPv3 traps/informs are received and
  linked to the right device in loopback simulation
- [x] Malformed traps are rejected; hostile varbind text remains bounded plain
  data in the versioned stream payload

## Alerts

- [x] Alert rules validate threshold conditions, enforce site scope and access
  capabilities, and record management changes in the audit log
- [x] Active alert deduplication and open/acknowledged/resolved transitions are
  recorded in immutable, site-scoped history
- [x] A device or link going down raises an alert within 2 minutes
- [x] Threshold conditions honor configured duration, restart after a long
  sample gap or counter reset, and resolve when the condition clears
- [x] Recovery resolves the alert and queues a recovery email
- [x] A flapping link does not send repeated alerts
- [x] Email dispatch includes the right device and fault details
- [x] Telegram linking requires an authenticated session, creates hashed
  single-use tokens, rejects expired and group-chat links, and supports
  disconnecting without exposing the linked chat ID
- [x] Telegram alert recipients are limited to active linked alert viewers for
  the affected site and Super Admins; messages escape untrusted HTML
- [x] The alert screen filters open, acknowledged and resolved alerts, lists all
  site-authorized alerts, and displays each alert's transition history
- [x] Telegram delivery retry exhaustion stores a sanitized error type, and
  queued delivery is cancelled when the user loses access or unlinks
- [ ] Telegram alerts arrive with the right device and fault
- [x] Acknowledge works from the web app and Telegram, and updates the message
- [x] An unlinked or unauthorised Telegram user cannot acknowledge
- [x] If email is unavailable, delivery is retried and the failure is shown
- [x] If Telegram is unavailable, delivery is retried and the failure is shown

The Telegram delivery checks use a mocked Bot API. Verify real delivery only
after configuring a bot username and token in a private test chat.

## Dashboard

- [x] Dashboard device status counts distinguish online, offline and unknown,
  and exclude inactive devices and sites the user cannot access
- [x] Dashboard alert counts and recent alerts include only active alerts at
  sites the user can access
- [x] Users without device or alert view capability do not receive those summary
  sections; users without dashboard capability are denied
- [x] The browser refreshes dashboard data every 30 seconds and when returning
  to a visible tab
- [x] Losing the connection shows a banner and the time of the last successful
  data while keeping the existing dashboard visible
- [ ] Figures match the device and alert lists in the running Docker app

## Load and Reliability

- [x] Worker heartbeats identify missing or stale services; the System Health
  view is restricted to Super Admin and does not reveal service errors
- [x] `/health/ready/` returns only 200/503 for database/Redis readiness, and
  the external HTTPS check reports connection failures and non-200 responses
- [x] TASK-036 creates a real backup and restores PostgreSQL and durable Redis
  into disposable containers, verifies restored data and checksums, and
  removes the test containers without using application data volumes
- [ ] 1,000 devices are polled with no missed cycles for 24 hours
- [ ] Alerts still arrive within 2 minutes under that load
- [ ] Restarting any one service loses no queued alerts
- [ ] The outside check reports when the server is down
- [ ] Backup, restore, update and rollback all work

`tests/integration/test_polling_alerts_load.py` runs 1,000 synthetic devices
through the poll scheduler, metric stream consumer, alert evaluator, and
email/Telegram delivery workers. Direct pytest runs use SQLite and an
in-memory Redis-compatible stream for the quick smoke profile. The
`scripts/run_task037_load_test.py` wrapper instead provisions disposable
TimescaleDB and Redis containers and uses the real database and Redis stream;
it never connects to or mounts the application stack. Outbound email and
Telegram senders are mocked, and SNMP responses are simulated. The 24-hour
soak must use this wrapper: set `MIBPULSE_LOAD_TEST_DURATION_SECONDS=86400` and
`MIBPULSE_LOAD_TEST_INTERVAL_SECONDS=30` before running it. The temporary
database retains each sample until teardown, so reserve disk space for
approximately 2.88 million samples. Keep the 24-hour and two-minute acceptance
boxes unchecked: the user asked to stop the 24-hour soak before completion.
The passing 65-second timed run does not establish 24-hour reliability.

## Interface

Test at these widths, in dark and light themes:

- [ ] 375 px (phone)
- [ ] 768 px (tablet)
- [ ] 1440 px (desktop)
- [ ] 1920 × 1080 (TV wallboard)

Also:

- [ ] Loading, empty, error and success states appear where needed
- [ ] Every action can be done with the keyboard, with visible focus
- [ ] Text contrast is at least 4.5:1
- [ ] Status is clear without relying on colour

## Later Releases

Expand these into full checks when each phase starts.

- [ ] **OLT:** ONU status and light levels match the OLT for each vendor
- [ ] **Fault grouping:** a fibre cut and a power outage each give one correct alert
- [ ] **Sync:** an empty or damaged sheet does not wipe or overwrite good records
- [ ] **Privacy:** client details are masked for roles without permission
- [ ] **Maps:** link direction, rates and colours match the interface graphs
- [ ] **IPAM:** duplicate IPs, overlaps and nearly full pools are flagged
- [ ] **Configuration:** a change is backed up and shown line by line
- [ ] **Advanced features:** flows, BGP, diagnostics and approved actions have checks

## Release Gate

Release only when automated tests pass, every check above for that release passes,
and no known data-loss or security fault is open.
