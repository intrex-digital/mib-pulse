import logging
import signal
from threading import Event

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections
from integrations.telegram import TelegramAPIError, get_telegram_updates

from apps.accounts.telegram import handle_telegram_update
from apps.alerts.telegram_actions import handle_telegram_callback
from apps.alerts.telegram_delivery import process_telegram_deliveries
from apps.system_health.services import service_heartbeat

LOGGER = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Send queued alerts and link Telegram accounts through private chats."

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--once",
            action="store_true",
            help="Process one batch of queued alert messages and exit.",
        )
        parser.add_argument(
            "--batch-size",
            type=int,
            default=50,
            help="Maximum Telegram messages to claim per delivery batch.",
        )
        parser.add_argument(
            "--poll-timeout",
            type=int,
            default=None,
            help="Long-poll timeout in seconds (defaults to the configured value).",
        )
        parser.add_argument(
            "--retry-interval",
            type=int,
            default=5,
            help="Seconds to wait after a Telegram API error.",
        )

    def handle(self, *args, **options) -> None:
        batch_size = options["batch_size"]
        poll_timeout = options["poll_timeout"] or settings.TELEGRAM_POLL_TIMEOUT_SECONDS
        retry_interval = options["retry_interval"]
        if batch_size < 1:
            raise CommandError("--batch-size must be a positive integer.")
        if not 1 <= poll_timeout <= 50:
            raise CommandError("--poll-timeout must be between 1 and 50 seconds.")
        if retry_interval < 1:
            raise CommandError("--retry-interval must be a positive integer.")

        if options["once"]:
            processed = process_telegram_deliveries(limit=batch_size)
            self.stdout.write(f"Processed {processed} Telegram alert deliveries.")
            return
        if not settings.TELEGRAM_BOT_TOKEN or not settings.TELEGRAM_BOT_USERNAME:
            raise CommandError(
                "Configure TELEGRAM_BOT_USERNAME and the "
                "TELEGRAM_BOT_TOKEN_FILE secret."
            )

        stopped = Event()

        def request_shutdown(signum, frame) -> None:
            stopped.set()

        previous_handlers = {}
        for signum in (signal.SIGINT, signal.SIGTERM):
            previous_handlers[signum] = signal.signal(signum, request_shutdown)

        offset = None
        self.stdout.write("Telegram bot worker started using long polling.")
        with service_heartbeat("telegram-bot"):
            try:
                while not stopped.is_set():
                    close_old_connections()
                    process_telegram_deliveries(limit=batch_size)
                    close_old_connections()
                    try:
                        updates = get_telegram_updates(
                            offset=offset,
                            timeout=poll_timeout,
                        )
                    except TelegramAPIError as error:
                        LOGGER.warning(
                            "Telegram update polling failed.",
                            extra={"error_type": type(error).__name__},
                        )
                        stopped.wait(retry_interval)
                        continue

                    for update in updates:
                        try:
                            if "callback_query" in update:
                                handle_telegram_callback(update)
                            else:
                                handle_telegram_update(update)
                        except TelegramAPIError as error:
                            LOGGER.warning(
                                "Telegram update reply failed.",
                                extra={
                                    "error_type": type(error).__name__,
                                    "update_id": update["update_id"],
                                },
                            )
                            break
                        offset = update["update_id"] + 1
                        close_old_connections()
                    process_telegram_deliveries(limit=batch_size)
            finally:
                for signum, handler in previous_handlers.items():
                    signal.signal(signum, handler)
                close_old_connections()
                self.stdout.write("Telegram bot worker stopped.")
