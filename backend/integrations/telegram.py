import json
from typing import Any
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from django.conf import settings

MAX_RESPONSE_BYTES = 1_048_576
_METHODS = frozenset({"getUpdates", "sendMessage"})


class TelegramAPIError(RuntimeError):
    pass


class TelegramConfigurationError(TelegramAPIError):
    pass


class TelegramTransportError(TelegramAPIError):
    pass


class _RejectRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def call_telegram_api(method: str, payload: dict[str, Any]) -> Any:
    token = settings.TELEGRAM_BOT_TOKEN
    if not token:
        raise TelegramConfigurationError("Telegram bot token is not configured.")
    if method not in _METHODS:
        raise ValueError(f"Unsupported Telegram Bot API method: {method}.")

    request = Request(
        f"https://api.telegram.org/bot{token}/{method}",
        data=json.dumps(payload, separators=(",", ":")).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with build_opener(_RejectRedirects()).open(
            request,
            timeout=settings.TELEGRAM_API_TIMEOUT_SECONDS,
        ) as response:
            response_body = response.read(MAX_RESPONSE_BYTES + 1)
    except (OSError, TimeoutError, URLError):
        raise TelegramTransportError("Telegram API request failed.") from None

    if len(response_body) > MAX_RESPONSE_BYTES:
        raise TelegramAPIError("Telegram API response exceeded the size limit.")
    try:
        result = json.loads(response_body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise TelegramAPIError("Telegram API returned invalid JSON.") from None
    if not isinstance(result, dict) or result.get("ok") is not True:
        raise TelegramAPIError("Telegram API rejected the request.")
    if "result" not in result:
        raise TelegramAPIError("Telegram API response is missing its result.")
    return result["result"]


def get_telegram_updates(*, offset: int | None, timeout: int) -> list[dict[str, Any]]:
    if not 1 <= timeout <= 50:
        raise ValueError("Telegram long-poll timeout must be between 1 and 50 seconds.")
    payload: dict[str, Any] = {
        "timeout": timeout,
        "allowed_updates": ["message"],
    }
    if offset is not None:
        payload["offset"] = offset
    result = call_telegram_api("getUpdates", payload)
    if not isinstance(result, list) or len(result) > 100:
        raise TelegramAPIError("Telegram API returned an invalid update batch.")
    for update in result:
        if (
            not isinstance(update, dict)
            or not isinstance(update.get("update_id"), int)
            or isinstance(update.get("update_id"), bool)
        ):
            raise TelegramAPIError("Telegram API returned an invalid update.")
    return result


def send_telegram_message(*, chat_id: str, text: str) -> None:
    if not chat_id.isdecimal() or int(chat_id) < 1:
        raise TelegramAPIError("Telegram chat ID is invalid.")
    if not text or len(text) > 4096:
        raise TelegramAPIError("Telegram message length is invalid.")
    call_telegram_api(
        "sendMessage",
        {
            "chat_id": int(chat_id),
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        },
    )
