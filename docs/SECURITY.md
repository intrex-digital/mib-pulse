# Security Requirements

MibPulse holds credentials for network devices and contact details of clients. A
flaw in it can expose the whole network. These requirements apply from the first
task. Items marked *(proposed)* need your confirmation.

## Main Risks

| Risk | Defence |
| --- | --- |
| Device credentials are stolen | Encryption, least privilege, no secrets in logs |
| Someone changes a device without permission | Server-side checks, confirmation, audit |
| Client details leak | Role-based masking, limited sharing |
| Text from a device runs as code | Escaping, content security policy |
| Command injection | Argument lists, validation |
| MibPulse is used to reach internal services | Limits on diagnostics, webhooks and imports |
| Fake traps or a flood hides a real fault | Source checks, rate limits |

## Authentication

- Every page, API and WebSocket requires login, except the login itself and
  approved embeds and status pages.
- Passwords are stored with Django's salted hashing. Failed logins are limited.
- Five failures for the same identifier and client within 15 minutes trigger a
  15-minute lockout; attempt records store only a keyed hash and expire after a day.
- TOTP is optional for every role. Once enabled, the authenticator code or an
  unused recovery code is required after the password in both app and Django
  admin login.
- Setting up or disabling TOTP requires the account password. Setup secrets are
  encrypted at rest; recovery codes are shown once and stored only as hashes.
- Session cookies are `Secure`, `HttpOnly` and `SameSite`, with CSRF protection and
  a 30-minute idle timeout.
- API tokens are stored hashed, scoped, expiring and revocable.

## Authorization

- The server checks role and site scope on every request, live message, export and
  bot command. The UI is never trusted to do it.
- Users see and act only on what their role and sites allow.
- The accepted capability matrix is:

  | Role | Capabilities |
  | --- | --- |
  | Super Admin | All capabilities; unrestricted site access |
  | NOC Lead | Dashboard, map, device and alert viewing; alert management |
  | Fiber Tech | Dashboard, map, device and alert viewing; client details |
  | IPAM Manager | Dashboard, map, device and IPAM viewing; IPAM management |
  | Read-Only Viewer | Dashboard and map viewing only |

- Every non-Super-Admin role is limited to explicitly assigned active sites.
  No site assignments means no site-scoped access. Super Admin can access all
  sites, including inactive ones. Inactive users have no capabilities.
- DRF views must declare a required capability; an unannotated view is denied.
  Site-scoped list views must filter their querysets by assigned sites as well
  as enforce object-level checks.
- Audit events are visible only to Super Admin. Record event metadata without
  credentials, secrets, tokens, or request bodies.
- Telegram pairing is restricted to a private chat and a one-time token created
  by the authenticated user. Bot-originated actions need a linked, active user
  with permission.
- High-risk changes need two-person approval once remediation is built.

## Secrets

- Never in frontend code, source control, images, logs, errors or general API
  responses. Only show a newly generated TOTP provisioning secret and recovery
  codes once to the authenticated user during setup; never return stored values.
- Compose reads the Django signing key and database/Redis credentials from
  read-only file-backed secrets. Keep local secret files outside Git and Docker
  build contexts; use a production secret manager for network-accessible
  deployments. Direct environment values are supported only for local Django
  development.
- `TOTP_ENCRYPTION_KEY` is a separate mounted secret. Keep it stable and backed
  up; losing or rotating it makes enrolled authenticator secrets unreadable.
- SMTP credentials are mounted only in the email worker through
  `secrets/email_host_password`; keep that file out of source control and images.
  Alert mail goes only to active users authorized to view alerts at that site
  and Super Admins. Alert APIs expose delivery state but not recipient addresses
  or message bodies.
- The Telegram bot token is mounted only in the optional bot worker through
  `secrets/telegram_bot_token`; keep it out of source control and images.
  Telegram alerts go only to active linked users authorized to view alerts at
  that site and Super Admins. APIs never expose Telegram chat IDs or delivery
  message bodies.
- Device passwords, community strings and keys are encrypted in the database.
  `DEVICE_CREDENTIAL_ENCRYPTION_KEY` is a mounted secret and is backed up
  separately from the TOTP key.
- The UI can replace a saved secret but never read it back.
- The Google service account can only read the needed sheet. The RADIUS database
  account is read-only.

## Device Access

- Prefer SNMPv3 with authentication and privacy. SNMP v1 and v2c send community
  strings in clear text, so use them only on a management network.
- Use read-only SNMP and device accounts unless a change needs more.
- The SNMP client only issues GET and GETNEXT walk requests to saved device
  records. Requests have bounded timeouts, retries and walk sizes; error messages
  never include credential values.
- Device discovery templates are bounded, validated JSON data containing numeric
  OIDs and display labels; they are not executable code.
- Verify SSH host keys. Telnet is off unless an administrator enables it per device.
- Traps and flows are accepted only from known devices and are rate limited. They
  can be spoofed, so confirm a serious fault by polling.
- The trap receiver matches authenticated communities/users to registered
  device addresses, bounds notification payloads and queue depth, and appends to
  a durable Redis stream. SNMPv3 trap engine IDs are read using saved device
  credentials. Restrict the published UDP 162 port to management networks.
- Port scans and probes run only against authorised address ranges.

## Database

- Use the Django ORM or parameterised queries only.
- Django connects through PgBouncer with a dedicated non-superuser database
  account. PostgreSQL and Redis are internal-only in the initial Compose stack.
- PostgreSQL and Redis need passwords and are not reachable from outside the server.
- Audit events are append-only for the application and retain actor/target
  identity snapshots rather than depending on deletable user or target rows.
- Backups are encrypted, kept off the server and restore-tested.

## Input

- Validate type, length and format on the server.
- Treat SNMP strings, syslog text, traps, sheet rows and RADIUS data as untrusted.
  Escape them in the UI and in Telegram HTML messages.
- Never build a shell or CLI command by joining unchecked text.
- Escape exported CSV cells that begin with `=`, `+`, `-` or `@`.

## APIs

- TLS for all network-accessible web traffic. The initial local Compose stack
  uses loopback-only HTTP and must not be exposed publicly.
- Validate every request body and parameter, and allow only expected fields.
- Limit request size and rate, especially for login, tokens and webhooks.
- The optional Telegram worker uses outbound long polling; do not expose a
  Telegram webhook endpoint for the private deployment.
- Outgoing webhooks and URL probes cannot reach MibPulse's own services or
  cloud metadata addresses.
- Embed and status page tokens are read-only, expiring and revocable, and show no
  client details.

## File Uploads

Uploads include MIB files, driver and template files, map images and imports.

- Check the file type by content, and limit size and row count.
- Generate the stored filename. Never use an uploaded name as a path.
- Store uploads outside the code and web root, and never run them.
- Parse YAML with safe loading only. Only Super Admin can add drivers.
- Do not accept SVG as a map image *(proposed)*.

## Running the Server

- `DEBUG` is off in production.
- Containers run as non-root with the fewest permissions that work.
- In the initial Compose stack only the loopback-bound proxy publishes a port;
  PostgreSQL, PgBouncer and Redis have no host ports.
- Django emits JSON logs and redacts common sensitive fields in structured
  context. Never include secret values in log messages.
- Device configuration backups may contain passwords. Encrypt them and limit who
  can view them.

## Privacy

- Collect only the client data a feature needs.
- Mask phone, email and address unless the role needs them.
- Send client details only to approved Telegram groups or users.
- Set retention periods for client data, logs and audit records.

## Supply Chain

- Pin dependencies and image versions, and commit lock files.
- Scan dependencies, images and secrets in CI.

## Before Each Release

- [ ] Security review of changed features
- [ ] Permission tests pass for every role and site
- [ ] No known high or critical vulnerability
- [ ] No secrets or real client data in the repository or images
- [ ] Checks in `TEST_PLAN.md` pass
