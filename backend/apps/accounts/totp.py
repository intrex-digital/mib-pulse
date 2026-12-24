import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote, urlencode

from config.secrets import read_secret
from cryptography.fernet import Fernet, InvalidToken
from django.core.exceptions import ImproperlyConfigured

TOTP_PERIOD_SECONDS = 30
TOTP_DIGITS = 6
TOTP_WINDOW_STEPS = 1
TOTP_ISSUER = "MibPulse"
RECOVERY_CODE_COUNT = 8


def _fernet() -> Fernet:
    key = read_secret("TOTP_ENCRYPTION_KEY")
    try:
        return Fernet(key.encode("ascii"))
    except (UnicodeEncodeError, ValueError) as error:
        raise ImproperlyConfigured(
            "TOTP_ENCRYPTION_KEY must be a valid Fernet key."
        ) from error


def encrypt_totp_secret(secret: str) -> str:
    return _fernet().encrypt(secret.encode("ascii")).decode("ascii")


def decrypt_totp_secret(encrypted_secret: str) -> str:
    try:
        return _fernet().decrypt(encrypted_secret.encode("ascii")).decode("ascii")
    except (InvalidToken, UnicodeDecodeError) as error:
        raise ImproperlyConfigured(
            "The TOTP encryption key cannot decrypt a stored authenticator secret."
        ) from error


def generate_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _secret_bytes(secret: str) -> bytes:
    normalized = secret.strip().upper()
    padded = normalized + "=" * (-len(normalized) % 8)
    return base64.b32decode(padded, casefold=True)


def generate_totp_code(secret: str, step: int) -> str:
    digest = hmac.new(
        _secret_bytes(secret),
        struct.pack(">Q", step),
        hashlib.sha1,
    ).digest()
    offset = digest[-1] & 0x0F
    truncated = int.from_bytes(digest[offset : offset + 4], "big") & 0x7FFFFFFF
    return f"{truncated % (10**TOTP_DIGITS):0{TOTP_DIGITS}d}"


def verify_totp_code(
    secret: str,
    code: str,
    *,
    timestamp: float | None = None,
    last_step: int | None = None,
) -> int | None:
    if len(code) != TOTP_DIGITS or any(
        character < "0" or character > "9" for character in code
    ):
        return None

    current_step = int(
        (time.time() if timestamp is None else timestamp) // TOTP_PERIOD_SECONDS
    )
    for step in range(
        current_step + TOTP_WINDOW_STEPS,
        current_step - TOTP_WINDOW_STEPS - 1,
        -1,
    ):
        if step < 0 or (last_step is not None and step <= last_step):
            continue
        if hmac.compare_digest(generate_totp_code(secret, step), code):
            return step
    return None


def provisioning_uri(secret: str, account_name: str) -> str:
    label = quote(f"{TOTP_ISSUER}:{account_name}", safe="")
    query = urlencode(
        {
            "secret": secret,
            "issuer": TOTP_ISSUER,
            "algorithm": "SHA1",
            "digits": TOTP_DIGITS,
            "period": TOTP_PERIOD_SECONDS,
        }
    )
    return f"otpauth://totp/{label}?{query}"


def generate_recovery_codes() -> tuple[list[str], list[str]]:
    codes = []
    for _ in range(RECOVERY_CODE_COUNT):
        value = secrets.token_hex(16).upper()
        codes.append("-".join(value[index : index + 4] for index in range(0, 32, 4)))
    return codes, [hash_recovery_code(code) for code in codes]


def hash_recovery_code(code: str) -> str:
    normalized = code.replace("-", "").upper()
    return hashlib.sha256(normalized.encode("ascii")).hexdigest()


def consume_recovery_code(code: str, code_hashes: list[str]) -> list[str] | None:
    normalized = code.replace("-", "").upper()
    if len(normalized) != 32 or any(
        character not in "0123456789ABCDEF" for character in normalized
    ):
        return None

    supplied_hash = hash_recovery_code(normalized)
    remaining = list(code_hashes)
    matched_index = next(
        (
            index
            for index, stored_hash in enumerate(remaining)
            if hmac.compare_digest(supplied_hash, stored_hash)
        ),
        None,
    )
    if matched_index is None:
        return None
    del remaining[matched_index]
    return remaining
