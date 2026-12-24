import uuid

from django.db import models
from django.db.models import Q


class MetricSample(models.Model):
    pk = models.CompositePrimaryKey("id", "observed_at")

    id = models.UUIDField(default=uuid.uuid4, editable=False)
    observed_at = models.DateTimeField()
    device_id = models.PositiveBigIntegerField()
    interface_id = models.PositiveBigIntegerField(null=True, blank=True)
    metric = models.CharField(max_length=128)
    value = models.DecimalField(max_digits=20, decimal_places=0)
    schema_version = models.PositiveSmallIntegerField(default=1)
    counter_bits = models.PositiveSmallIntegerField(null=True, blank=True)
    sys_uptime = models.PositiveBigIntegerField(null=True, blank=True)
    delta_value = models.DecimalField(
        max_digits=20,
        decimal_places=0,
        null=True,
        blank=True,
    )
    counter_reset = models.BooleanField(default=False)
    counter_wrapped = models.BooleanField(default=False)

    class Meta:
        db_table = "metrics_sample"
        ordering = ["-observed_at"]
        indexes = [
            models.Index(
                fields=("device_id", "interface_id", "metric", "observed_at"),
                name="metric_device_series_idx",
            ),
            models.Index(
                fields=("interface_id", "metric", "observed_at"),
                name="metric_iface_series_idx",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(value__gte=-(1 << 63)),
                name="metric_sample_value_minimum",
            ),
            models.CheckConstraint(
                condition=Q(delta_value__isnull=True) | Q(delta_value__gte=0),
                name="metric_sample_delta_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(counter_bits__isnull=True) | Q(counter_bits__in=(32, 64)),
                name="metric_sample_counter_width",
            ),
            models.CheckConstraint(
                condition=Q(counter_reset=False) | Q(delta_value__isnull=True),
                name="metric_sample_reset_no_delta",
            ),
            models.CheckConstraint(
                condition=Q(counter_wrapped=False)
                | (Q(counter_bits__in=(32, 64)) & Q(delta_value__isnull=False)),
                name="metric_sample_wrap_has_delta",
            ),
            models.CheckConstraint(
                condition=Q(schema_version=1),
                name="metric_sample_schema_version",
            ),
        ]
