import signal
from threading import Event

from django.core.management.base import BaseCommand, CommandError

from apps.alerts.email_delivery import process_alert_email_deliveries
from apps.system_health.services import service_heartbeat


class Command(BaseCommand):
    help = "Deliver queued alert email notifications."

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--once",
            action="store_true",
            help="Process one batch and exit.",
        )
        parser.add_argument(
            "--batch-size",
            type=int,
            default=50,
            help="Maximum number of deliveries to claim per batch.",
        )
        parser.add_argument(
            "--interval",
            type=int,
            default=15,
            help="Seconds to wait between batches.",
        )

    def handle(self, *args, **options) -> None:
        batch_size = options["batch_size"]
        interval = options["interval"]
        if batch_size < 1:
            raise CommandError("--batch-size must be a positive integer.")
        if interval < 1:
            raise CommandError("--interval must be a positive integer.")

        if options["once"]:
            processed = process_alert_email_deliveries(limit=batch_size)
            self.stdout.write(f"Processed {processed} alert email deliveries.")
            return

        stopped = Event()

        def request_shutdown(signum, frame) -> None:
            stopped.set()

        previous_handlers = {}
        for signum in (signal.SIGINT, signal.SIGTERM):
            previous_handlers[signum] = signal.signal(signum, request_shutdown)
        self.stdout.write("Alert email worker started.")
        with service_heartbeat("email-worker"):
            try:
                while not stopped.is_set():
                    process_alert_email_deliveries(limit=batch_size)
                    stopped.wait(interval)
            finally:
                for signum, handler in previous_handlers.items():
                    signal.signal(signum, handler)
                self.stdout.write("Alert email worker stopped.")
