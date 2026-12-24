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
$env:SQLITE_DB_PATH = "backend\mibpulse.sqlite3"
$env:DJANGO_SECRET_KEY = (& backend\.venv\Scripts\python.exe -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())")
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

The authentication API is under `/api/auth/`: fetch `csrf/` before sending
JSON `identifier` and `password` to `login/`, then send the returned CSRF token
in the `X-CSRFToken` header for login and `logout/`. The identifier accepts a
username or, when one is set, a unique email address.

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
