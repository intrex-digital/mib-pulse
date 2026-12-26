# Local Compose stack

This Compose configuration is for local development and binds the web proxy
only to `127.0.0.1`. It is not a production deployment: HTTP is unencrypted,
and file-backed Compose secrets are local read-only mounts, not an encrypted
secret manager. Do not expose this stack to a network.

## Start locally

From the repository root in PowerShell:

```powershell
if (!(Test-Path .env)) {
    Copy-Item .env.example .env
}
New-Item -ItemType Directory -Force secrets | Out-Null

function New-RandomHexSecret {
    $bytes = New-Object byte[] 32
    $generator = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $generator.GetBytes($bytes)
    } finally {
        $generator.Dispose()
    }
    [System.BitConverter]::ToString($bytes).Replace("-", "").ToLowerInvariant()
}

$envValues = @{}
foreach ($line in Get-Content .env) {
    if ($line -match '^([^#=]+)=(.*)$') {
        $envValues[$matches[1]] = $matches[2]
    }
}
$dbAppUser = $envValues["DB_APP_USER"]
if ($dbAppUser -notmatch '^[a-z_][a-z0-9_]{0,62}$') {
    throw "DB_APP_USER in .env must be a lowercase PostgreSQL role name."
}

$postgresPassword = New-RandomHexSecret
$dbAppPassword = New-RandomHexSecret
$redisCachePassword = New-RandomHexSecret
$redisDurablePassword = New-RandomHexSecret
$djangoKey = & python -c "import secrets; print(secrets.token_urlsafe(50))"
if ($LASTEXITCODE -ne 0 -or !$djangoKey) {
    throw "Could not generate the Django secret key."
}
if (!(Test-Path secrets\totp_encryption_key)) {
    $totpEncryptionKey = & python -c "import base64,secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"
    if ($LASTEXITCODE -ne 0 -or !$totpEncryptionKey) {
        throw "Could not generate the TOTP encryption key."
    }
    Set-Content secrets\totp_encryption_key -Value $totpEncryptionKey -NoNewline -Encoding Ascii
}
if (!(Test-Path secrets\device_credential_encryption_key)) {
    $deviceCredentialKey = & python -c "import base64,secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"
    if ($LASTEXITCODE -ne 0 -or !$deviceCredentialKey) {
        throw "Could not generate the device credential encryption key."
    }
    Set-Content secrets\device_credential_encryption_key -Value $deviceCredentialKey -NoNewline -Encoding Ascii
}
foreach ($optionalSecret in @("email_host_password", "telegram_bot_token")) {
    if (!(Test-Path "secrets\$optionalSecret")) {
        New-Item -ItemType File -Path "secrets\$optionalSecret" | Out-Null
    }
}

Set-Content secrets\postgres_password -Value $postgresPassword -NoNewline -Encoding Ascii
Set-Content secrets\db_app_password -Value $dbAppPassword -NoNewline -Encoding Ascii
Set-Content secrets\django_secret_key -Value $djangoKey -NoNewline -Encoding Ascii
Set-Content secrets\pgbouncer_userlist -Value "`"$dbAppUser`" `"$dbAppPassword`"" -Encoding Ascii

$cacheConfig = @(
    "requirepass $redisCachePassword",
    "maxmemory 256mb",
    "maxmemory-policy allkeys-lru",
    'save ""',
    "appendonly no"
) -join "`n"
Set-Content secrets\redis_cache.conf -Value $cacheConfig -Encoding Ascii
Set-Content secrets\redis_cache_password -Value $redisCachePassword -NoNewline -Encoding Ascii

$durableConfig = @(
    "requirepass $redisDurablePassword",
    "maxmemory 1gb",
    "maxmemory-policy noeviction",
    "appendonly yes",
    "appendfsync everysec"
) -join "`n"
Set-Content secrets\redis_durable.conf -Value $durableConfig -Encoding Ascii
Set-Content secrets\redis_durable_password -Value $redisDurablePassword -NoNewline -Encoding Ascii

docker compose --env-file .env -f deploy\compose.yaml up --build -d
docker compose --env-file .env -f deploy\compose.yaml run --rm backend python manage.py migrate
```

For an existing stack, create `secrets\redis_durable_password` with the same
password as the `requirepass` directive in `secrets\redis_durable.conf`; do not
rotate the Redis password as part of this update.

Open <http://127.0.0.1:8080>. Create an administrator with:

```powershell
docker compose --env-file .env -f deploy\compose.yaml run --rm backend python manage.py createsuperuser
```

The database initialization script creates TimescaleDB and a separate,
non-superuser Django role. Initialization scripts run only when PostgreSQL's
data volume is empty. Removing volumes destroys the local database and Redis
durable data.

The cache Redis uses bounded memory and eviction without persistence. The
durable Redis uses AOF persistence, a dedicated volume, and `noeviction`.
Neither Redis nor PostgreSQL/PgBouncer publishes a host port. Keep
`secrets\redis_cache_password` synchronized with the `requirepass` in
`secrets\redis_cache.conf`.
The Django signing key, TOTP and device-credential encryption keys, PostgreSQL
passwords, PgBouncer auth list and Redis configuration are mounted from
`secrets/`, including the durable Redis client password, which is ignored by
Git and excluded from Docker build contexts.
The optional email and Telegram bot secrets are also mounted from
`secrets/email_host_password` and `secrets/telegram_bot_token`; the setup creates
empty files when these integrations are unused. To enable Telegram, set
`TELEGRAM_BOT_USERNAME` in `.env`, put the BotFather token in
`secrets/telegram_bot_token`, then start the worker with
`docker compose --env-file .env -f deploy\compose.yaml --profile telegram up --build -d`.
Django reads `DJANGO_SECRET_KEY_FILE`, `TOTP_ENCRYPTION_KEY_FILE`,
`DEVICE_CREDENTIAL_ENCRYPTION_KEY_FILE` and `DB_PASSWORD_FILE`;
local development can still use their environment-variable counterparts. Keep
the TOTP encryption key stable and backed up; losing or rotating it prevents
authenticator secrets from being decrypted. Keep the device credential key
stable and backed up separately; losing or rotating it makes stored device
credentials unreadable.

## Health monitoring

The Super Admin **System health** screen shows database/Redis readiness and
worker heartbeats. Worker heartbeats are updated every 15 seconds; a worker
without a heartbeat in the last 60 seconds is unhealthy. The optional Telegram
worker is shown as not configured when Telegram credentials are absent.
Compose health checks use the same heartbeat timeout for worker containers.

The proxy exposes a minimal `GET /health/ready/` endpoint for an independent
uptime monitor. It returns `200 OK` only when Django can reach PostgreSQL and
both Redis instances; otherwise it returns `503` with an empty body. It exposes
no service details and should only be published through a separately
configured TLS ingress. This Compose stack remains bound to loopback and is
not publicly reachable.

From an independent Linux host or uptime-monitor runner, set the URL and run:

```sh
MIBPULSE_HEALTH_URL=https://mibpulse.example.com/health/ready/ \
  bash scripts/check_external.sh
```

The script requires HTTPS, accepts only the readiness path, and exits
unsuccessfully on connection errors or a non-200 response. Schedule it on the
external host and configure notifications there; do not run the check from the
MibPulse server itself.

## Linux server operations

`scripts/mibpulse.sh` provides the standard Docker Compose operations. Run it
from a checked-out MibPulse repository on a Linux host with Bash, Git, Docker
Compose v2, OpenSSL, Python 3, `curl`, `sha256sum`, and `install` available:

```sh
./scripts/mibpulse.sh setup
./scripts/mibpulse.sh status
./scripts/mibpulse.sh backup
./scripts/mibpulse.sh update
./scripts/mibpulse.sh rollback
```

`setup` copies `.env.example` only when `.env` is absent, creates missing
file-backed secrets without overwriting existing ones, starts the stack, runs
Django migrations, and waits for service health. If a PostgreSQL data volume
already exists and a required secret is missing, setup stops; restore that
deployment's original secret instead of generating replacement credentials.
Review `.env` deployment settings before exposing any endpoint.

`backup` writes a PostgreSQL custom-format dump and a durable Redis RDB snapshot
to `backups/` by default. Set `MIBPULSE_BACKUP_DIR` to use protected storage
outside the repository. The completed directory has mode `0700`; its data,
manifest, and checksum files have mode `0600`. The script verifies both data
files and publishes the directory only after both snapshots succeed. `.env`
and `secrets/` are intentionally excluded: protect and back up secrets
separately. PostgreSQL and Redis snapshots are captured independently and are
not one cross-service atomic point-in-time backup.

Run the restore drill with:

```sh
DJANGO_SECRET_KEY=task036-test-only python -m pytest tests/integration/test_backup_restore.py -q
```

The test creates a real backup from disposable PostgreSQL and Redis containers,
restores it into fresh containers, and checks representative database and key
data. It uses no application data volumes or network access and removes only
its uniquely named test containers and anonymous volumes. The Redis RDB is
loaded into a fresh instance with AOF disabled so the snapshot is used as the
restore source. Docker and the pinned PostgreSQL and Redis images must be
available locally; otherwise the test skips.

Run the TASK-037 polling/alert smoke test from PowerShell with:

```powershell
$env:DJANGO_SECRET_KEY = "task037-test-only"
python -m pytest tests/integration/test_polling_alerts_load.py -q -s
```

It uses an isolated Django test database and 1,000 synthetic devices; it does
not insert data into the running Compose stack. Direct pytest runs use SQLite
and an in-memory stream adapter. For a real Redis and TimescaleDB smoke run,
invoke `python scripts/run_task037_load_test.py`; it creates disposable
containers, binds their ports only to loopback, and removes the containers,
anonymous volumes, and network afterward. The email and Telegram senders are
mocked, and SNMP responses are simulated. By default, the test runs three
cycles and prints a JSON summary. To run the 24-hour soak:

```powershell
$env:MIBPULSE_LOAD_TEST_DURATION_SECONDS = "86400"
$env:MIBPULSE_LOAD_TEST_INTERVAL_SECONDS = "30"
python scripts/run_task037_load_test.py
```

The wrapper requires Docker Desktop and the pinned TimescaleDB and Redis images
to be available locally. The soak writes one sample per device per cycle to
its disposable TimescaleDB (about 2.88 million rows); allow sufficient disk
space. Leave the 24-hour acceptance unchecked until that run passes.

`update` requires a clean Git worktree, fetches the saved deployment branch
(override with `MIBPULSE_BRANCH`), refuses non-fast-forward changes, creates a
backup, applies migrations, rebuilds/restarts Compose, and checks container
health and `/health/ready/`. Keep migrations compatible with the previously
running application. If the update fails, it attempts to rebuild the prior
application revision; applied database migrations are not reversed.
`rollback` deploys the previously recorded application revision and preserves
current PostgreSQL and Redis data. It never runs a schema downgrade or restores
a backup. Inspect the database and take an explicit recovery action if a
migration itself requires data restoration.

`status` reports the Git/deployment revisions, Compose container states, and
readiness. Deployment tracking is stored in the ignored `.mibpulse/` directory;
backups and this local state are not committed. A single-operation lock prevents
overlapping setup, backup, update, and rollback commands. If a process is
forcibly killed and leaves `.mibpulse/operation.lock`, verify the recorded PID
is no longer running before removing the stale lock. Set
`COMPOSE_PROFILES=telegram` in `.env` when the optional Telegram worker should
be managed with the rest of the stack.

Django application logs are newline-delimited JSON on standard error.
They include a UTC timestamp, level, logger, message and safe structured
`extra` fields. Sensitive extra-field names are redacted; do not put secrets in
log messages.

If upgrading a previously initialized database, reuse its existing
`POSTGRES_PASSWORD`, `DB_APP_PASSWORD` and `DJANGO_SECRET_KEY` values when
creating the matching files under `secrets/`. Keep using the same
`TOTP_ENCRYPTION_KEY` after users enroll an authenticator. Changing a secret
file does not rotate credentials already stored in an initialized database.

## Production prerequisite

Before any network-accessible deployment, configure a public TLS endpoint and
certificate, force HTTPS, set `DJANGO_SECURE_COOKIES=true`, set deployment
hostnames and trusted origins, and provide secrets through an appropriate
production secret manager. Review container resource limits, backups, firewall
rules, and secret rotation before exposing the service. This local HTTP proxy
does not terminate TLS.
