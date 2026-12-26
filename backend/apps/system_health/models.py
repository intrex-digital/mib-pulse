from django.db import models


class ServiceHeartbeat(models.Model):
    service_name = models.CharField(max_length=40, primary_key=True)
    last_seen_at = models.DateTimeField()

    class Meta:
        db_table = "system_health_heartbeat"
        ordering = ("service_name",)

    def __str__(self) -> str:
        return self.service_name
