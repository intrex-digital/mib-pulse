import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured


def read_secret(name: str) -> str:
    file_variable = f"{name}_FILE"
    file_path = os.environ.get(file_variable)
    if file_path is not None:
        if not file_path:
            raise ImproperlyConfigured(
                f"{file_variable} must name a readable secret file."
            )
        try:
            value = Path(file_path).read_text(encoding="utf-8").rstrip("\r\n")
        except (OSError, UnicodeError) as error:
            raise ImproperlyConfigured(
                f"Unable to read the configured {name} secret file."
            ) from error
    else:
        value = os.environ.get(name)

    if not value:
        raise ImproperlyConfigured(
            f"{name} must be set directly or through {file_variable}."
        )
    return value


def read_optional_secret(name: str) -> str:
    file_variable = f"{name}_FILE"
    file_path = os.environ.get(file_variable)
    if file_path is not None:
        if not file_path:
            raise ImproperlyConfigured(
                f"{file_variable} must name a readable secret file."
            )
        try:
            return Path(file_path).read_text(encoding="utf-8").rstrip("\r\n")
        except (OSError, UnicodeError) as error:
            raise ImproperlyConfigured(
                f"Unable to read the configured {name} secret file."
            ) from error
    return os.environ.get(name, "")
