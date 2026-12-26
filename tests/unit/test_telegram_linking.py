import hashlib
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from apps.accounts.models import Site, TelegramLinkToken, User, UserRole
from apps.accounts.telegram import (
    TelegramLinkResult,
    complete_telegram_link,
    handle_telegram_update,
)
from apps.audit.models import AuditEvent
from django.test import Client, override_settings
from django.urls import reverse
from django.utils import timezone

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _fast_password_hasher():
    with override_settings(
        PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"]
    ):
        yield


def _user(
    username: str,
    *,
    role: UserRole = UserRole.NOC_LEAD,
    sites: tuple[Site, ...] = (),
) -> User:
    user = User.objects.create_user(
        username=username,
        password="Strong-unique-password-512!",
        role=role,
    )
    user.sites.add(*sites)
    return user


@override_settings(TELEGRAM_BOT_USERNAME="mibpulse_test_bot")
def test_user_can_create_a_one_time_private_chat_link() -> None:
    user = _user("north-noc")
    client = Client(enforce_csrf_checks=True)
    client.force_login(user)
    csrf_response = client.get(reverse("accounts:csrf"))
    endpoint = reverse("accounts:telegram-link")

    status_response = client.get(endpoint)
    link_response = client.post(
        endpoint,
        HTTP_X_CSRFTOKEN=csrf_response.json()["csrfToken"],
    )

    assert status_response.status_code == 200
    assert status_response.json() == {
        "isConfigured": True,
        "isLinked": False,
        "linkedAt": None,
    }
    assert link_response.status_code == 201
    result = link_response.json()
    parsed_url = urlparse(result["linkUrl"])
    token = parse_qs(parsed_url.query)["start"][0]
    link_token = TelegramLinkToken.objects.get(user=user)
    assert parsed_url.scheme == "https"
    assert parsed_url.netloc == "t.me"
    assert parsed_url.path == "/mibpulse_test_bot"
    assert link_token.token_hash == hashlib.sha256(token.encode()).hexdigest()
    assert token not in link_token.token_hash
    assert link_token.expires_at > timezone.now()
    assert token not in str(
        AuditEvent.objects.get(action="telegram.link_token_issued").details
    )


@override_settings(TELEGRAM_BOT_USERNAME="mibpulse_test_bot")
def test_private_start_links_account_once_and_status_hides_chat_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = _user("north-noc")
    client = Client()
    client.force_login(user)
    link_response = client.post(reverse("accounts:telegram-link"))
    token = parse_qs(urlparse(link_response.json()["linkUrl"]).query)["start"][0]
    sent_messages: list[tuple[str, str]] = []
    monkeypatch.setattr(
        "apps.accounts.telegram.send_telegram_message",
        lambda *, chat_id, text: sent_messages.append((chat_id, text)),
    )
    update = {
        "update_id": 17,
        "message": {
            "chat": {"id": 248_012_345, "type": "private"},
            "from": {"id": 248_012_345},
            "text": f"/start@mibpulse_test_bot {token}",
        },
    }

    handle_telegram_update(update)
    result = complete_telegram_link(token, 248_012_345)
    status_response = client.get(reverse("accounts:telegram-link"))
    user.refresh_from_db()

    assert result == TelegramLinkResult.ALREADY_LINKED
    assert user.telegram_chat_id == "248012345"
    assert user.telegram_linked_at is not None
    assert len(sent_messages) == 1
    assert "linked to MibPulse alerts" in sent_messages[0][1]
    assert status_response.json()["isLinked"] is True
    assert "telegram_chat_id" not in status_response.json()
    assert AuditEvent.objects.filter(action="telegram.account_linked").exists()


@override_settings(TELEGRAM_BOT_USERNAME="mibpulse_test_bot")
def test_link_tokens_expire_cannot_be_reused_or_link_group_chats(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = _user("north-noc")
    client = Client()
    client.force_login(user)
    link_response = client.post(reverse("accounts:telegram-link"))
    token = parse_qs(urlparse(link_response.json()["linkUrl"]).query)["start"][0]
    link = TelegramLinkToken.objects.get(user=user)
    link.expires_at = timezone.now() - timedelta(seconds=1)
    link.save(update_fields=("expires_at",))
    sent_messages: list[tuple[str, str]] = []
    monkeypatch.setattr(
        "apps.accounts.telegram.send_telegram_message",
        lambda *, chat_id, text: sent_messages.append((chat_id, text)),
    )

    handle_telegram_update(
        {
            "update_id": 18,
            "message": {
                "chat": {"id": 248_012_345, "type": "private"},
                "from": {"id": 248_012_345},
                "text": f"/start {token}",
            },
        }
    )
    handle_telegram_update(
        {
            "update_id": 19,
            "message": {
                "chat": {"id": -100_248_012_345, "type": "group"},
                "from": {"id": 248_012_345},
                "text": f"/start {token}",
            },
        }
    )
    handle_telegram_update(
        {
            "update_id": 20,
            "message": {
                "chat": {"id": 248_012_345, "type": "private"},
                "from": {"id": 248_012_345},
                "text": f"/start@another_bot {token}",
            },
        }
    )

    assert complete_telegram_link(token, 248_012_345) == TelegramLinkResult.INVALID
    user.refresh_from_db()
    assert user.telegram_chat_id is None
    assert len(sent_messages) == 1
    assert "invalid or expired" in sent_messages[0][1]


@override_settings(TELEGRAM_BOT_USERNAME="")
def test_linking_requires_bot_configuration_and_authentication() -> None:
    user = _user("north-noc")
    client = Client()
    client.force_login(user)

    unconfigured = client.post(reverse("accounts:telegram-link"))
    anonymous = Client().get(reverse("accounts:telegram-link"))

    assert unconfigured.status_code == 503
    assert anonymous.status_code in {401, 403}


@override_settings(TELEGRAM_BOT_USERNAME="mibpulse_test_bot")
def test_user_can_disconnect_linked_telegram_account() -> None:
    user = _user("north-noc")
    user.telegram_chat_id = "248012345"
    user.telegram_linked_at = timezone.now()
    user.save(update_fields=("telegram_chat_id", "telegram_linked_at"))
    client = Client()
    client.force_login(user)

    response = client.delete(reverse("accounts:telegram-link"))

    assert response.status_code == 204
    user.refresh_from_db()
    assert user.telegram_chat_id is None
    assert user.telegram_linked_at is None
    assert AuditEvent.objects.filter(action="telegram.account_unlinked").exists()
