import hashlib
import re
import secrets
from datetime import datetime, timedelta
from enum import StrEnum

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from integrations.telegram import send_telegram_message

from apps.accounts.models import TelegramLinkToken, User
from apps.audit.services import record_event

LINK_TOKEN_TTL = timedelta(minutes=15)
_START_COMMAND = re.compile(
    r"^/start(?:@([A-Za-z0-9_]{5,32}))?(?:\s+([A-Za-z0-9_-]{32,64}))?$"
)


class TelegramLinkError(ValueError):
    pass


class TelegramLinkResult(StrEnum):
    LINKED = "linked"
    ALREADY_LINKED = "already_linked"
    ALREADY_IN_USE = "already_in_use"
    INVALID = "invalid"


def create_telegram_link(user_id: int) -> tuple[str, datetime]:
    bot_username = settings.TELEGRAM_BOT_USERNAME
    if not bot_username:
        raise TelegramLinkError("Telegram linking is not configured.")

    now = timezone.now()
    expires_at = now + LINK_TOKEN_TTL
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()

    with transaction.atomic():
        user = User.objects.select_for_update().get(pk=user_id)
        if not user.is_active:
            raise TelegramLinkError("Inactive accounts cannot link Telegram.")
        TelegramLinkToken.objects.filter(
            user=user,
            used_at__isnull=True,
            expires_at__gt=now,
        ).update(expires_at=now)
        TelegramLinkToken.objects.create(
            user=user,
            token_hash=token_hash,
            expires_at=expires_at,
        )
        record_event(
            actor=user,
            action="telegram.link_token_issued",
            target_type="user",
            target_id=user.pk,
            target_label=user.get_username(),
        )

    return f"https://t.me/{bot_username}?start={token}", expires_at


def complete_telegram_link(token: str, chat_id: int) -> TelegramLinkResult:
    if not token or len(token) > 64 or chat_id < 1:
        return TelegramLinkResult.INVALID
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    token_reference = (
        TelegramLinkToken.objects.filter(token_hash=token_hash)
        .values("pk", "user_id")
        .first()
    )
    if token_reference is None:
        return TelegramLinkResult.INVALID

    now = timezone.now()
    chat_id_value = str(chat_id)
    with transaction.atomic():
        user = (
            User.objects.select_for_update()
            .filter(pk=token_reference["user_id"])
            .first()
        )
        link = (
            TelegramLinkToken.objects.select_for_update()
            .filter(
                pk=token_reference["pk"],
                user_id=token_reference["user_id"],
            )
            .first()
        )
        if user is None or link is None:
            return TelegramLinkResult.INVALID
        if link.used_at is not None:
            if user.is_active and user.telegram_chat_id == chat_id_value:
                return TelegramLinkResult.ALREADY_LINKED
            return TelegramLinkResult.INVALID
        if not user.is_active or link.expires_at <= now:
            return TelegramLinkResult.INVALID

        if (
            User.objects.filter(telegram_chat_id=chat_id_value)
            .exclude(pk=user.pk)
            .exists()
        ):
            return TelegramLinkResult.ALREADY_IN_USE

        user.telegram_chat_id = chat_id_value
        user.telegram_linked_at = now
        try:
            with transaction.atomic():
                user.save(update_fields=("telegram_chat_id", "telegram_linked_at"))
        except IntegrityError:
            return TelegramLinkResult.ALREADY_IN_USE

        link.used_at = now
        link.save(update_fields=("used_at",))
        record_event(
            actor=user,
            action="telegram.account_linked",
            target_type="user",
            target_id=user.pk,
            target_label=user.get_username(),
        )
    return TelegramLinkResult.LINKED


def unlink_telegram_account(user_id: int) -> bool:
    with transaction.atomic():
        user = User.objects.select_for_update().get(pk=user_id)
        if user.telegram_chat_id is None:
            return False
        user.telegram_chat_id = None
        user.telegram_linked_at = None
        user.save(update_fields=("telegram_chat_id", "telegram_linked_at"))
        TelegramLinkToken.objects.filter(
            user=user,
            used_at__isnull=True,
        ).update(expires_at=timezone.now())
        record_event(
            actor=user,
            action="telegram.account_unlinked",
            target_type="user",
            target_id=user.pk,
            target_label=user.get_username(),
        )
    return True


def handle_telegram_update(update: dict[str, object]) -> None:
    message = update.get("message")
    if not isinstance(message, dict):
        return
    chat = message.get("chat")
    sender = message.get("from")
    text = message.get("text")
    if (
        not isinstance(chat, dict)
        or not isinstance(sender, dict)
        or chat.get("type") != "private"
        or not isinstance(chat.get("id"), int)
        or isinstance(chat.get("id"), bool)
        or not isinstance(sender.get("id"), int)
        or isinstance(sender.get("id"), bool)
        or chat["id"] != sender["id"]
        or not isinstance(text, str)
        or not text.startswith("/start")
    ):
        return

    match = _START_COMMAND.fullmatch(text.strip())
    if (
        match is not None
        and match.group(1) is not None
        and match.group(1).casefold() != settings.TELEGRAM_BOT_USERNAME.casefold()
    ):
        return
    if match is None:
        reply = (
            "To link your account, sign in to MibPulse and create a new "
            "Telegram link from your account menu."
        )
    else:
        token = match.group(2)
        if token is None:
            reply = (
                "To link your account, sign in to MibPulse and create a new "
                "Telegram link from your account menu."
            )
        else:
            result = complete_telegram_link(token, chat["id"])
            reply = {
                TelegramLinkResult.LINKED: (
                    "Your Telegram account is now linked to MibPulse alerts."
                ),
                TelegramLinkResult.ALREADY_LINKED: (
                    "This Telegram account is already linked to your MibPulse account."
                ),
                TelegramLinkResult.ALREADY_IN_USE: (
                    "This Telegram account is already linked to a MibPulse account."
                ),
                TelegramLinkResult.INVALID: (
                    "This link is invalid or expired. Create a new link in MibPulse."
                ),
            }[result]

    send_telegram_message(chat_id=str(chat["id"]), text=reply)
