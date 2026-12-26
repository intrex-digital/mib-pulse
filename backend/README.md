# Django backend

This project uses Django 5.2 LTS and Django REST Framework. SQLite is configured
for local development. The local Compose stack uses PostgreSQL through
PgBouncer; see [the deployment guide](../deploy/README.md).

## Local setup (PowerShell)

Run these commands from the repository root:

```powershell
python -m venv backend\.venv
backend\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.lock
$env:DJANGO_DEBUG = "true"
$env:DJANGO_CSRF_TRUSTED_ORIGINS = "http://127.0.0.1:5173,http://localhost:5173"
$env:SQLITE_DB_PATH = "backend\mibpulse.sqlite3"
$env:DJANGO_SECRET_KEY = (& backend\.venv\Scripts\python.exe -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())")
New-Item -ItemType Directory -Force secrets | Out-Null
if (!(Test-Path secrets\device_credential_encryption_key)) {
    $deviceCredentialKey = & backend\.venv\Scripts\python.exe -c "import base64,secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"
    if ($LASTEXITCODE -ne 0 -or !$deviceCredentialKey) {
        throw "Could not generate the device credential encryption key."
    }
    Set-Content secrets\device_credential_encryption_key -Value $deviceCredentialKey -NoNewline -Encoding Ascii
}
$env:DEVICE_CREDENTIAL_ENCRYPTION_KEY_FILE = (Resolve-Path secrets\device_credential_encryption_key).Path
if (!(Test-Path secrets\totp_encryption_key)) {
    $totpKey = & backend\.venv\Scripts\python.exe -c "import base64,secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"
    if ($LASTEXITCODE -ne 0 -or !$totpKey) {
        throw "Could not generate the TOTP encryption key."
    }
    Set-Content secrets\totp_encryption_key -Value $totpKey -NoNewline -Encoding Ascii
}
$env:TOTP_ENCRYPTION_KEY_FILE = (Resolve-Path secrets\totp_encryption_key).Path
backend\.venv\Scripts\python.exe backend\manage.py migrate
backend\.venv\Scripts\python.exe backend\manage.py runserver
```

TASK-008 introduces a custom user model, which must be present before the
database's initial Django auth migrations. If you have an existing database
from before TASK-008, keep it as-is and point `SQLITE_DB_PATH` at a fresh file;
there is no automatic conversion from Django's original user table.

The secret key is required and must not be committed. `DJANGO_DEBUG` should be
false outside local development. `DJANGO_SECURE_COOKIES` defaults to enabled
when debug is off; the loopback-only HTTP Compose setup explicitly disables
secure cookies for local browser testing. Compose reads the Django key and
database password from mounted files; standalone local development may set
`DJANGO_SECRET_KEY` and `DB_PASSWORD` directly. Django logs JSON to stderr with
standard fields and structured `extra` context.
Keep `TOTP_ENCRYPTION_KEY` stable and backed up after users enroll an
authenticator; changing it makes stored TOTP secrets unreadable.
Keep `DEVICE_CREDENTIAL_ENCRYPTION_KEY` stable and backed up separately;
changing or losing it makes stored device credentials unreadable.
Telegram account linking is enabled by setting `TELEGRAM_BOT_USERNAME`; sending
alerts additionally requires `TELEGRAM_BOT_TOKEN_FILE` to point to a secret file
and the `telegram` Compose profile to run `run_telegram_bot`. The local
development server does not run the bot worker automatically.

The authentication API is under `/api/auth/`: fetch `csrf/` before sending
JSON `identifier` and `password` to `login/`, then send the returned CSRF token
in the `X-CSRFToken` header for login and `logout/`. The identifier accepts a
username or, when one is set, a unique email address.
The user and site administration API is restricted to users with the
`user.manage` capability. It supports listing users, creating accounts, editing
roles and active site assignments, deactivating accounts, and setting a new
password; passwords and TOTP secrets are never returned.

TOTP is optional. While signed in, `GET totp/status/` reports enrollment state;
`POST totp/setup/` accepts the current password and returns a provisioning URI
and secret for authenticator enrollment. Confirm it with a code at
`POST totp/enable/` and save the one-time recovery codes in that response.
TOTP-enabled password logins return `totpRequired`; complete them by posting a
code or recovery code to `POST login/totp/`. Disable enrollment with the
password and a current TOTP or recovery code at `POST totp/disable/`. All
mutating requests require CSRF. Django admin login also requires the second
factor for enrolled accounts.

## Checks

With the development environment installed and `DJANGO_SECRET_KEY` set:

```powershell
backend\.venv\Scripts\ruff.exe check backend tests
backend\.venv\Scripts\ruff.exe format --check backend tests
backend\.venv\Scripts\python.exe backend\manage.py check
backend\.venv\Scripts\pytest.exe
```

The runtime container installs `requirements.lock`; local development and CI
install `requirements-dev.lock`.
