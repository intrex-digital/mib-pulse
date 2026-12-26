import pytest
from apps.accounts.models import Site, User, UserRole
from apps.alerts.models import (
    Alert,
    AlertState,
    AlertTelegramDelivery,
    AlertTelegramEvent,
    AlertTelegramStatus,
)
from apps.alerts.services import create_alert
from apps.alerts.telegram_actions import handle_telegram_callback
from apps.alerts.telegram_delivery import process_telegram_deliveries
from django.test import override_settings
from django.utils import timezone
from integrations.telegram import (
    answer_telegram_callback_query,
    edit_telegram_alert_message,
    get_telegram_updates,
    send_telegram_alert_message,
)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _fast_password_hasher():
    with override_settings(
        PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"]
    ):
        yield


def _linked_user(
    username: str,
    *,
    role: UserRole,
    site: Site,
    chat_id: int,
) -> User:
    user = User.objects.create_user(
        username=username,
        password="Strong-unique-password-512!",
        role=role,
    )
    user.sites.add(site)
    user.telegram_chat_id = str(chat_id)
    user.telegram_linked_at = timezone.now()
    user.save(update_fields=("telegram_chat_id", "telegram_linked_at"))
    return user


def _alert(site: Site, user: User) -> tuple[Alert, AlertTelegramDelivery]:
    alert, _ = create_alert(
        deduplication_key=f"ack:{site.pk}:{user.pk}",
        title="Core uplink down",
        site=site,
        actor=user,
    )
    delivery = AlertTelegramDelivery.objects.get(
        alert=alert,
        user=user,
        event=AlertTelegramEvent.OPENED,
    )
    delivery.status = AlertTelegramStatus.SENT
    delivery.telegram_message_id = 701
    delivery.sent_at = timezone.now()
    delivery.save(
        update_fields=("status", "telegram_message_id", "sent_at", "updated_at")
    )
    return alert, delivery


def _callback(user_id: int, message_id: int, *, chat_type: str = "private") -> dict:
    return {
        "update_id": 17,
        "callback_query": {
            "id": "callback-17",
            "from": {"id": user_id},
            "message": {
                "message_id": message_id,
                "chat": {"id": user_id, "type": chat_type},
            },
            "data": "ack:1",
        },
    }


def test_private_linked_alert_manager_acknowledges_and_edits_telegram_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    site = Site.objects.create(name="North")
    user = _linked_user(
        "north-noc",
        role=UserRole.NOC_LEAD,
        site=site,
        chat_id=248_012_345,
    )
    alert, delivery = _alert(site, user)
    callback_answers: list[tuple[str, str]] = []
    edited_messages: list[tuple[str, int, str]] = []
    monkeypatch.setattr(
        "apps.alerts.telegram_actions.answer_telegram_callback_query",
        lambda *, callback_query_id, text: callback_answers.append(
            (callback_query_id, text)
        ),
    )
    monkeypatch.setattr(
        "apps.alerts.telegram_delivery.edit_telegram_alert_message",
        lambda *, chat_id, message_id, text: edited_messages.append(
            (chat_id, message_id, text)
        ),
    )

    update = _callback(248_012_345, delivery.telegram_message_id)
    update["callback_query"]["data"] = f"ack:{alert.pk}"
    handle_telegram_callback(update)
    alert.refresh_from_db()

    assert alert.state == AlertState.ACKNOWLEDGED
    assert alert.acknowledged_by == user
    assert callback_answers == [("callback-17", "Alert acknowledged.")]
    assert AlertTelegramDelivery.objects.filter(
        alert=alert,
        user=user,
        event=AlertTelegramEvent.ACKNOWLEDGED,
        telegram_message_id=delivery.telegram_message_id,
        status=AlertTelegramStatus.PENDING,
    ).exists()
    assert process_telegram_deliveries(limit=1) == 1
    assert edited_messages and edited_messages[0][:2] == (
        "248012345",
        delivery.telegram_message_id,
    )
    assert "Alert acknowledged" in edited_messages[0][2]

    repeated = _callback(248_012_345, delivery.telegram_message_id)
    repeated["callback_query"]["id"] = "callback-18"
    repeated["callback_query"]["data"] = f"ack:{alert.pk}"
    handle_telegram_callback(repeated)
    assert callback_answers[-1] == (
        "callback-18",
        "This alert was already acknowledged.",
    )
    assert (
        AlertTelegramDelivery.objects.filter(
            alert=alert,
            event=AlertTelegramEvent.ACKNOWLEDGED,
        ).count()
        == 1
    )


@pytest.mark.parametrize(
    ("role", "chat_type", "expected_reply"),
    [
        (
            UserRole.FIBER_TECH,
            "private",
            "This Telegram account cannot acknowledge alerts.",
        ),
        (
            UserRole.NOC_LEAD,
            "group",
            "Acknowledge alerts from your linked private chat.",
        ),
    ],
)
def test_unauthorized_or_group_callbacks_cannot_acknowledge(
    monkeypatch: pytest.MonkeyPatch,
    role: UserRole,
    chat_type: str,
    expected_reply: str,
) -> None:
    site = Site.objects.create(name="North")
    user = _linked_user(
        f"operator-{role.value}",
        role=role,
        site=site,
        chat_id=248_012_345,
    )
    alert, delivery = _alert(site, user)
    replies: list[str] = []
    monkeypatch.setattr(
        "apps.alerts.telegram_actions.answer_telegram_callback_query",
        lambda *, callback_query_id, text: replies.append(text),
    )

    update = _callback(248_012_345, delivery.telegram_message_id, chat_type=chat_type)
    update["callback_query"]["data"] = f"ack:{alert.pk}"
    handle_telegram_callback(update)

    alert.refresh_from_db()
    assert alert.state == AlertState.OPEN
    assert replies == [expected_reply]


def test_telegram_api_helpers_send_inline_ack_and_accept_callback_updates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, dict[str, object]]] = []

    def fake_call(method: str, payload: dict[str, object]) -> object:
        calls.append((method, payload))
        if method == "sendMessage":
            return {"message_id": 42}
        if method == "getUpdates":
            return [{"update_id": 1, "callback_query": {}}]
        return True

    monkeypatch.setattr("integrations.telegram.call_telegram_api", fake_call)

    assert (
        send_telegram_alert_message(
            chat_id="248012345",
            text="<b>Alert</b>",
            alert_id=29,
            can_acknowledge=True,
        )
        == 42
    )
    send_telegram_alert_message(
        chat_id="248012345",
        text="<b>Alert</b>",
        alert_id=30,
        can_acknowledge=False,
    )
    edit_telegram_alert_message(
        chat_id="248012345",
        message_id=42,
        text="<b>Acknowledged</b>",
    )
    answer_telegram_callback_query(
        callback_query_id="callback-1",
        text="Alert acknowledged.",
    )
    updates = get_telegram_updates(offset=None, timeout=20)

    assert calls[0][1]["reply_markup"] == {
        "inline_keyboard": [[{"text": "Acknowledge", "callback_data": "ack:29"}]]
    }
    assert "reply_markup" not in calls[1][1]
    assert calls[2][0] == "editMessageText"
    assert calls[2][1]["reply_markup"] == {"inline_keyboard": []}
    assert calls[3][0] == "answerCallbackQuery"
    assert calls[4][1]["allowed_updates"] == ["message", "callback_query"]
    assert updates[0]["update_id"] == 1
