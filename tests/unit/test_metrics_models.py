from datetime import datetime, timezone
from decimal import Decimal

import pytest
from apps.metrics.models import MetricSample
from django.db import IntegrityError, transaction


@pytest.mark.django_db
def test_metric_sample_uses_composite_key_and_decimal_storage() -> None:
    observed_at = datetime(2026, 12, 24, tzinfo=timezone.utc)
    sample = MetricSample.objects.create(
        observed_at=observed_at,
        device_id=42,
        interface_id=3,
        metric="ifHCInOctets",
        value=Decimal("123456789"),
        counter_bits=64,
    )

    assert sample.pk == (sample.id, observed_at)
    assert MetricSample.objects.get(pk=sample.pk).value == Decimal("123456789")
    assert MetricSample._meta.get_field("value").max_digits == 20


@pytest.mark.django_db
def test_metric_sample_rejects_negative_values() -> None:
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            MetricSample.objects.create(
                observed_at=datetime(2026, 12, 24, tzinfo=timezone.utc),
                device_id=42,
                metric="ifInOctets",
                value=Decimal("-1"),
            )
