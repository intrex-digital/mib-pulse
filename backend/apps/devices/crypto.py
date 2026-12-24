from config.secrets import read_secret
from cryptography.fernet import Fernet, InvalidToken
from django.core.exceptions import ImproperlyConfigured


def _fernet() -> Fernet:
    key = read_secret("DEVICE_CREDENTIAL_ENCRYPTION_KEY")
    try:
        return Fernet(key.encode("ascii"))
    except (UnicodeEncodeError, ValueError) as error:
        raise ImproperlyConfigured(
            "DEVICE_CREDENTIAL_ENCRYPTION_KEY must be a valid Fernet key."
        ) from error


def encrypt_device_credential(value: str) -> str:
    if not value:
        return ""
    return _fernet().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_device_credential(value: str) -> str:
    if not value:
        return ""
    try:
        return _fernet().decrypt(value.encode("ascii")).decode("utf-8")
    except (InvalidToken, UnicodeDecodeError, UnicodeEncodeError) as error:
        raise ImproperlyConfigured(
            "The device credential key cannot decrypt a stored credential."
        ) from error
