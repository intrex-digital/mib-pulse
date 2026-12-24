from pathlib import Path

import pytest
from config.secrets import read_secret
from django.core.exceptions import ImproperlyConfigured


def test_secret_file_takes_precedence_over_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    secret_file = tmp_path / "secret"
    secret_file.write_text("mounted-value\n", encoding="utf-8")
    monkeypatch.setenv("TEST_SECRET_FILE", str(secret_file))
    monkeypatch.setenv("TEST_SECRET", "environment-value")

    assert read_secret("TEST_SECRET") == "mounted-value"


def test_secret_can_fall_back_to_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TEST_SECRET_FILE", raising=False)
    monkeypatch.setenv("TEST_SECRET", "environment-value")

    assert read_secret("TEST_SECRET") == "environment-value"


def test_unreadable_secret_file_does_not_fall_back_to_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("TEST_SECRET_FILE", str(tmp_path / "missing-secret"))
    monkeypatch.setenv("TEST_SECRET", "environment-value")

    with pytest.raises(ImproperlyConfigured, match="Unable to read"):
        read_secret("TEST_SECRET")


def test_empty_secret_file_is_rejected(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    secret_file = tmp_path / "empty-secret"
    secret_file.write_text("\n", encoding="utf-8")
    monkeypatch.setenv("TEST_SECRET_FILE", str(secret_file))

    with pytest.raises(ImproperlyConfigured, match="TEST_SECRET must be set"):
        read_secret("TEST_SECRET")


def test_missing_secret_fails_explicitly(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TEST_SECRET_FILE", raising=False)
    monkeypatch.delenv("TEST_SECRET", raising=False)

    with pytest.raises(ImproperlyConfigured, match="TEST_SECRET must be set"):
        read_secret("TEST_SECRET")
