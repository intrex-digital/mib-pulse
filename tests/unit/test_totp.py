import base64
from urllib.parse import parse_qs, urlparse

import pytest
from apps.accounts.totp import (
    consume_recovery_code,
    decrypt_totp_secret,
    encrypt_totp_secret,
    generate_recovery_codes,
    generate_totp_code,
    provisioning_uri,
    verify_totp_code,
)


@pytest.fixture
def totp_encryption_key(monkeypatch: pytest.MonkeyPatch) -> None:
    key = base64.urlsafe_b64encode(bytes(range(32))).decode("ascii")
    monkeypatch.setenv("TOTP_ENCRYPTION_KEY", key)


def test_totp_matches_rfc_sha1_vector_and_rejects_replayed_steps() -> None:
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    code = generate_totp_code(secret, 1)

    assert code == "287082"
    assert verify_totp_code(secret, code, timestamp=59) == 1
    assert verify_totp_code(secret, code, timestamp=59, last_step=1) is None
    assert verify_totp_code(secret, "wrong", timestamp=59) is None


def test_totp_secret_is_encrypted_and_provisioning_uri_is_compatible(
    totp_encryption_key: None,
) -> None:
    secret = "JBSWY3DPEHPK3PXP"
    encrypted_secret = encrypt_totp_secret(secret)
    uri = provisioning_uri(secret, "noc_lead")
    query = parse_qs(urlparse(uri).query)

    assert secret not in encrypted_secret
    assert decrypt_totp_secret(encrypted_secret) == secret
    assert urlparse(uri).scheme == "otpauth"
    assert query["secret"] == [secret]
    assert query["issuer"] == ["MibPulse"]
    assert query["digits"] == ["6"]
    assert query["period"] == ["30"]


def test_recovery_codes_are_one_time_and_stored_as_hashes() -> None:
    recovery_codes, hashes = generate_recovery_codes()

    assert len(recovery_codes) == 8
    assert len(set(recovery_codes)) == len(recovery_codes)
    remaining = consume_recovery_code(recovery_codes[0], hashes)
    assert remaining is not None
    assert len(remaining) == 7
    assert consume_recovery_code(recovery_codes[0], remaining) is None
