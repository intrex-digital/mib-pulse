from django.core.exceptions import ValidationError
from django.db import NotSupportedError, models


class AuditEventQuerySet(models.QuerySet):
    def update(self, **kwargs: object) -> int:
        raise NotSupportedError("Audit events are append-only.")

    def delete(self) -> tuple[int, dict[str, int]]:
        raise NotSupportedError("Audit events are append-only.")


class AuditEvent(models.Model):
    occurred_at = models.DateTimeField(auto_now_add=True, db_index=True)
    actor_id = models.CharField(max_length=64, blank=True)
    actor_username = models.CharField(max_length=150, blank=True)
    action = models.CharField(max_length=100)
    target_type = models.CharField(max_length=100, blank=True)
    target_id = models.CharField(max_length=100, blank=True)
    target_label = models.CharField(max_length=200, blank=True)
    details = models.JSONField(default=dict, blank=True)

    objects = AuditEventQuerySet.as_manager()

    class Meta:
        ordering = ["-occurred_at", "-pk"]

    def save(self, *args: object, **kwargs: object) -> None:
        if not self._state.adding:
            raise ValidationError("Audit events are append-only.")
        if kwargs.get("force_update") or kwargs.get("update_fields") is not None:
            raise ValidationError("Audit events are append-only.")
        if self.pk is not None:
            manager = type(self)._base_manager
            if kwargs.get("using") is not None:
                manager = manager.using(kwargs["using"])
            if manager.filter(pk=self.pk).exists():
                raise ValidationError("Audit events are append-only.")
        kwargs["force_insert"] = True
        super().save(*args, **kwargs)

    def delete(self, *args: object, **kwargs: object) -> tuple[int, dict[str, int]]:
        raise ValidationError("Audit events are append-only.")

    def __str__(self) -> str:
        return f"{self.action} at {self.occurred_at:%Y-%m-%d %H:%M:%S %Z}"
