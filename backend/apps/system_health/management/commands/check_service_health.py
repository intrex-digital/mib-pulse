from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.system_health.models import ServiceHeartbeat
from apps.system_health.services import WORKER_SERVICES, is_service_healthy


class Command(BaseCommand):
    help = "Exit successfully only when the selected worker heartbeat is current."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--service", choices=WORKER_SERVICES, required=True)

    def handle(self, *args, **options) -> None:
        service_name = options["service"]
        last_seen_at = ServiceHeartbeat.objects.filter(
            service_name=service_name
        ).values_list("last_seen_at", flat=True).first()
        if not is_service_healthy(last_seen_at, now=timezone.now()):
            raise CommandError(f"The {service_name} service heartbeat is stale.")
