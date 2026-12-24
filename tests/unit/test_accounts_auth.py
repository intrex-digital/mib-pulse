import json

import pytest
from apps.accounts.admin import AccountsUserCreationForm
from apps.accounts.models import LoginAttempt
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.http import HttpResponse
from django.test import Client
from django.urls import reverse

pytestmark = pytest.mark.django_db

User = get_user_model()


def _json_post(
    client: Client,
    url_name: str,
    payload: dict[str, str],
    csrf_token: str | None = None,
) -> HttpResponse:
    headers = {"HTTP_X_CSRFTOKEN": csrf_token} if csrf_token else {}
    return client.post(
        reverse(url_name),
        data=json.dumps(payload),
        content_type="application/json",
        **headers,
    )


def _get_csrf_token(client: Client) -> str:
    response = client.get(reverse("accounts:csrf"))
    assert response.status_code == 200
    return response.json()["csrfToken"]


def test_login_accepts_username_or_case_insensitive_email() -> None:
    user = User.objects.create_user(
        username="noc_lead",
        email="Noc.Lead@example.test",
        password="a-strong-password",
    )

    client = Client(enforce_csrf_checks=True)
    csrf_token = _get_csrf_token(client)
    response = _json_post(
        client,
        "accounts:login",
        {"identifier": "NOC.LEAD@EXAMPLE.TEST", "password": "a-strong-password"},
        csrf_token,
    )

    assert response.status_code == 200
    assert response.json() == {
        "user": {"id": user.pk, "username": "noc_lead"},
    }
    assert client.session["_auth_user_id"] == str(user.pk)
    assert client.session.get_expiry_age() == 1800


def test_login_rotates_the_anonymous_session_key() -> None:
    user = User.objects.create_user(
        username="operator",
        email="operator@example.test",
        password="a-strong-password",
    )
    client = Client(enforce_csrf_checks=True)
    session = client.session
    session["pre_login_state"] = "preserved"
    session.save()
    old_session_key = session.session_key
    csrf_token = _get_csrf_token(client)

    response = _json_post(
        client,
        "accounts:login",
        {"identifier": "operator", "password": "a-strong-password"},
        csrf_token,
    )

    assert response.status_code == 200
    assert client.session.session_key != old_session_key
    assert client.session["_auth_user_id"] == str(user.pk)


def test_login_requires_csrf_and_logout_clears_the_session() -> None:
    User.objects.create_user(
        username="operator",
        email="operator@example.test",
        password="a-strong-password",
    )
    client = Client(enforce_csrf_checks=True)

    rejected = _json_post(
        client,
        "accounts:login",
        {"identifier": "operator", "password": "a-strong-password"},
    )
    assert rejected.status_code == 403

    response = _json_post(
        client,
        "accounts:login",
        {"identifier": "operator", "password": "a-strong-password"},
        _get_csrf_token(client),
    )
    assert response.status_code == 200

    logout_response = _json_post(
        client,
        "accounts:logout",
        {},
        _get_csrf_token(client),
    )
    assert logout_response.status_code == 204
    assert "_auth_user_id" not in client.session


def test_invalid_credentials_have_the_same_response() -> None:
    User.objects.create_user(
        username="operator",
        email="operator@example.test",
        password="a-strong-password",
    )
    client = Client()

    wrong_password = _json_post(
        client,
        "accounts:login",
        {"identifier": "operator", "password": "incorrect-password"},
    )
    unknown_identifier = _json_post(
        client,
        "accounts:login",
        {"identifier": "missing", "password": "incorrect-password"},
    )

    assert wrong_password.status_code == 401
    assert unknown_identifier.status_code == 401
    assert wrong_password.json() == unknown_identifier.json()


def test_repeated_failed_logins_lock_out_that_identifier_and_client() -> None:
    User.objects.create_user(
        username="operator",
        email="operator@example.test",
        password="a-strong-password",
    )
    client = Client()

    for _ in range(5):
        response = _json_post(
            client,
            "accounts:login",
            {"identifier": "operator", "password": "incorrect-password"},
        )
        assert response.status_code == 401

    locked_response = _json_post(
        client,
        "accounts:login",
        {"identifier": "operator", "password": "a-strong-password"},
    )

    assert locked_response.status_code == 401
    attempt = LoginAttempt.objects.get()
    assert attempt.failures == 5
    assert attempt.locked_until is not None


def test_email_and_username_are_unique_without_case_sensitivity() -> None:
    User.objects.create(username="operator", email="operator@example.test")

    with pytest.raises(IntegrityError), transaction.atomic():
        User.objects.create(username="another", email="OPERATOR@EXAMPLE.TEST")

    with pytest.raises(IntegrityError), transaction.atomic():
        User.objects.create(username="OPERATOR", email="another@example.test")


def test_admin_user_creation_allows_an_optional_email_address() -> None:
    assert "email" in AccountsUserCreationForm.base_fields
    assert not AccountsUserCreationForm.base_fields["email"].required
    assert {"role", "sites"} <= set(AccountsUserCreationForm.base_fields)


def test_users_without_email_can_be_created_with_unique_usernames() -> None:
    first_user = User.objects.create(username="first")
    second_user = User.objects.create(username="second")

    assert first_user.email == ""
    assert second_user.email == ""
