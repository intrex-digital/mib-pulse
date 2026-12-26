import logging
import os
import re
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

from config.secrets import read_optional_secret, read_secret

BASE_DIR = Path(__file__).resolve().parent.parent


def _environment_flag(name: str, default: str = "false") -> bool:
    value = os.environ.get(name, default).strip().lower()
    if value not in {"1", "0", "true", "false"}:
        raise ImproperlyConfigured(f"{name} must be true, false, 1, or 0.")
    return value in {"1", "true"}


SECRET_KEY = read_secret("DJANGO_SECRET_KEY")

DEBUG = _environment_flag("DJANGO_DEBUG")
SECURE_COOKIES = _environment_flag("DJANGO_SECURE_COOKIES", str(not DEBUG).lower())
ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
    if host.strip()
]
CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.environ.get("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",")
    if origin.strip()
]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "apps.accounts.apps.AccountsConfig",
    "apps.audit.apps.AuditConfig",
    "apps.devices.apps.DevicesConfig",
    "apps.alerts.apps.AlertsConfig",
    "apps.metrics.apps.MetricsConfig",
    "apps.system_health.apps.SystemHealthConfig",
]

AUTH_USER_MODEL = "accounts.User"
AUTHENTICATION_BACKENDS = ["apps.accounts.backends.UsernameOrEmailBackend"]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

DATABASE_HOST = os.environ.get("DB_HOST")
if DATABASE_HOST:
    required_database_settings = (
        "DB_NAME",
        "DB_USER",
        "DB_PORT",
    )
    missing_database_settings = [
        name for name in required_database_settings if not os.environ.get(name)
    ]
    if missing_database_settings:
        missing = ", ".join(missing_database_settings)
        raise ImproperlyConfigured(f"Missing required PostgreSQL settings: {missing}.")

    database_password = read_secret("DB_PASSWORD")
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ["DB_NAME"],
            "USER": os.environ["DB_USER"],
            "PASSWORD": database_password,
            "HOST": DATABASE_HOST,
            "PORT": os.environ["DB_PORT"],
            "CONN_MAX_AGE": 0,
            "CONN_HEALTH_CHECKS": True,
            "DISABLE_SERVER_SIDE_CURSORS": True,
            "OPTIONS": {"connect_timeout": 5},
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": os.environ.get("SQLITE_DB_PATH", BASE_DIR / "db.sqlite3"),
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

EMAIL_BACKEND = os.environ.get(
    "EMAIL_BACKEND",
    "django.core.mail.backends.smtp.EmailBackend",
).strip()
if not EMAIL_BACKEND:
    raise ImproperlyConfigured("EMAIL_BACKEND must name a Django email backend.")
EMAIL_HOST = os.environ.get("EMAIL_HOST", "").strip()
try:
    EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
    EMAIL_TIMEOUT = int(os.environ.get("EMAIL_TIMEOUT", "10"))
except ValueError as error:
    raise ImproperlyConfigured(
        "EMAIL_PORT and EMAIL_TIMEOUT must be integers."
    ) from error
if not 1 <= EMAIL_PORT <= 65_535:
    raise ImproperlyConfigured("EMAIL_PORT must be between 1 and 65535.")
if EMAIL_TIMEOUT <= 0:
    raise ImproperlyConfigured("EMAIL_TIMEOUT must be a positive integer.")
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "").strip()
EMAIL_HOST_PASSWORD = read_optional_secret("EMAIL_HOST_PASSWORD")
EMAIL_USE_TLS = _environment_flag("EMAIL_USE_TLS", "true")
EMAIL_USE_SSL = _environment_flag("EMAIL_USE_SSL")
if EMAIL_USE_TLS and EMAIL_USE_SSL:
    raise ImproperlyConfigured("EMAIL_USE_TLS and EMAIL_USE_SSL cannot both be true.")
DEFAULT_FROM_EMAIL = os.environ.get(
    "DEFAULT_FROM_EMAIL",
    "MibPulse <alerts@localhost>",
).strip()
if not DEFAULT_FROM_EMAIL or "\r" in DEFAULT_FROM_EMAIL or "\n" in DEFAULT_FROM_EMAIL:
    raise ImproperlyConfigured("DEFAULT_FROM_EMAIL must be a non-empty single line.")

TELEGRAM_BOT_USERNAME = (
    os.environ.get("TELEGRAM_BOT_USERNAME", "").strip().removeprefix("@")
)
if TELEGRAM_BOT_USERNAME and not re.fullmatch(
    r"[A-Za-z0-9_]{5,32}",
    TELEGRAM_BOT_USERNAME,
):
    raise ImproperlyConfigured("TELEGRAM_BOT_USERNAME is not a valid bot username.")
TELEGRAM_BOT_TOKEN = read_optional_secret("TELEGRAM_BOT_TOKEN")
try:
    TELEGRAM_POLL_TIMEOUT_SECONDS = int(
        os.environ.get("TELEGRAM_POLL_TIMEOUT_SECONDS", "20")
    )
    TELEGRAM_API_TIMEOUT_SECONDS = int(
        os.environ.get("TELEGRAM_API_TIMEOUT_SECONDS", "35")
    )
except ValueError as error:
    raise ImproperlyConfigured(
        "Telegram polling and API timeouts must be integers."
    ) from error
if not 1 <= TELEGRAM_POLL_TIMEOUT_SECONDS <= 50:
    raise ImproperlyConfigured(
        "TELEGRAM_POLL_TIMEOUT_SECONDS must be between 1 and 50."
    )
if TELEGRAM_API_TIMEOUT_SECONDS <= TELEGRAM_POLL_TIMEOUT_SECONDS:
    raise ImproperlyConfigured(
        "TELEGRAM_API_TIMEOUT_SECONDS must exceed the polling timeout."
    )

REDIS_CACHE_HOST = os.environ.get("REDIS_CACHE_HOST", "127.0.0.1")
REDIS_DURABLE_HOST = os.environ.get("REDIS_DURABLE_HOST", "127.0.0.1")
REDIS_CACHE_PASSWORD = read_optional_secret("REDIS_CACHE_PASSWORD")
REDIS_DURABLE_PASSWORD = read_optional_secret("REDIS_DURABLE_PASSWORD")
try:
    REDIS_CACHE_PORT = int(os.environ.get("REDIS_CACHE_PORT", "6379"))
    REDIS_DURABLE_PORT = int(os.environ.get("REDIS_DURABLE_PORT", "6379"))
except ValueError as error:
    raise ImproperlyConfigured("Redis ports must be integers.") from error
if not 1 <= REDIS_CACHE_PORT <= 65_535:
    raise ImproperlyConfigured("REDIS_CACHE_PORT must be between 1 and 65535.")
if not 1 <= REDIS_DURABLE_PORT <= 65_535:
    raise ImproperlyConfigured("REDIS_DURABLE_PORT must be between 1 and 65535.")

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = SECURE_COOKIES
SESSION_COOKIE_AGE = 1800
SESSION_SAVE_EVERY_REQUEST = True
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SECURE = SECURE_COOKIES

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
        "apps.accounts.permissions.HasCapability",
    ],
}

LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO").upper()
if LOG_LEVEL not in logging.getLevelNamesMapping():
    raise ImproperlyConfigured("LOG_LEVEL must be a valid Python logging level.")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "json": {
            "()": "config.logging.JsonFormatter",
        }
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "json",
        }
    },
    "root": {
        "handlers": ["console"],
        "level": LOG_LEVEL,
    },
    "loggers": {
        "django": {
            "handlers": ["console"],
            "level": LOG_LEVEL,
            "propagate": False,
        },
        "django.server": {
            "handlers": ["console"],
            "level": LOG_LEVEL,
            "propagate": False,
        },
    },
}
