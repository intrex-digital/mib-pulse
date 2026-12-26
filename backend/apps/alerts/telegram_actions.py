import re

from integrations.telegram import answer_telegram_callback_query

from apps.accounts.models import User
from apps.accounts.permissions import Capability, can_access_site, has_capability
from apps.alerts.models import (
    AlertState,
    AlertTelegramDelivery,
    AlertTelegramEvent,
    AlertTelegramStatus,
)
from apps.alerts.services import InvalidAlertTransition, transition_alert

_ACKNOWLEDGE_DATA = re.compile(r"^ack:([1-9][0-9]*)$")


def handle_telegram_callback(update: dict[str, object]) -> None:
    callback = update.get("callback_query")
    if not isinstance(callback, dict):
        return

    callback_id = callback.get("id")
    if not isinstance(callback_id, str) or not callback_id or len(callback_id) > 256:
        return

    data = callback.get("data")
    if not isinstance(data, str) or len(data) > 64:
        answer_telegram_callback_query(
            callback_query_id=callback_id,
            text="This alert action is invalid.",
        )
        return
    match = _ACKNOWLEDGE_DATA.fullmatch(data)
    if match is None:
        answer_telegram_callback_query(
            callback_query_id=callback_id,
            text="This alert action is not supported.",
        )
        return

    message = callback.get("message")
    sender = callback.get("from")
    chat = message.get("chat") if isinstance(message, dict) else None
    message_id = message.get("message_id") if isinstance(message, dict) else None
    sender_id = sender.get("id") if isinstance(sender, dict) else None
    chat_id = chat.get("id") if isinstance(chat, dict) else None
    if (
        not isinstance(message_id, int)
        or isinstance(message_id, bool)
        or message_id < 1
        or not isinstance(sender_id, int)
        or isinstance(sender_id, bool)
        or sender_id < 1
        or not isinstance(chat, dict)
        or chat.get("type") != "private"
        or not isinstance(chat_id, int)
        or isinstance(chat_id, bool)
        or chat_id < 1
        or chat_id != sender_id
    ):
        answer_telegram_callback_query(
            callback_query_id=callback_id,
            text="Acknowledge alerts from your linked private chat.",
        )
        return

    user = User.objects.filter(
        is_active=True,
        telegram_chat_id=str(sender_id),
    ).first()
    if user is None or not has_capability(user, Capability.ALERT_MANAGE):
        answer_telegram_callback_query(
            callback_query_id=callback_id,
            text="This Telegram account cannot acknowledge alerts.",
        )
        return

    delivery = (
        AlertTelegramDelivery.objects.select_related("alert__site")
        .filter(
            alert_id=int(match.group(1)),
            user=user,
            event=AlertTelegramEvent.OPENED,
            status=AlertTelegramStatus.SENT,
            telegram_message_id=message_id,
        )
        .first()
    )
    if delivery is None or not can_access_site(user, delivery.alert.site):
        answer_telegram_callback_query(
            callback_query_id=callback_id,
            text="This alert is not available to your account.",
        )
        return

    previous_state = delivery.alert.state
    try:
        transition_alert(
            delivery.alert_id,
            AlertState.ACKNOWLEDGED,
            actor=user,
            message="Acknowledged from Telegram.",
        )
    except InvalidAlertTransition:
        answer_telegram_callback_query(
            callback_query_id=callback_id,
            text="This alert can no longer be acknowledged.",
        )
        return

    answer_telegram_callback_query(
        callback_query_id=callback_id,
        text=(
            "Alert acknowledged."
            if previous_state == AlertState.OPEN
            else "This alert was already acknowledged."
        ),
    )
