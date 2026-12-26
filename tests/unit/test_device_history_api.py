from datetime import timedelta

import pytest
from apps.accounts.models import Site, User, UserRole
from apps.devices.models import Device, Interface
from apps.metrics.models import MetricSample
from django.test import Client
from django.urls import reverse
from django.utils import timezone

pytestmark = pytest.mark.django_db


def _client_for_site(site: Site, *, username: str = "operator") -> Client:
    user = User.objects.create_user(
        username=username,
        password="Strong-unique-password-512!",
        role=UserRole.NOC_LEAD,
    )
    user.sites.add(site)
    client = Client()
    client.force_login(user)
    return client


def _device(site: Site, *, name: str = "Router") -> Device:
    return Device.objects.create(
        site=site,
        name=name,
        management_address="192.0.2.10" if name == "Router" else "192.0.2.11",
    )


def _sample(
    device: Device,
    metric: str,
    value: int,
    observed_at,
    *,
    interface: Interface | None = None,
    delta: int | None = None,
) -> MetricSample:
    return MetricSample.objects.create(
        device_id=device.pk,
        interface_id=interface.pk if interface else None,
        metric=metric,
        value=value,
        delta_value=delta,
        observed_at=observed_at,
    )


def test_device_overview_returns_discovered_interfaces_with_access_scope() -> None:
    site = Site.objects.create(name="North")
    other_site = Site.objects.create(name="South")
    device = _device(site)
    hidden_device = _device(other_site, name="Hidden router")
    interface = Interface.objects.create(
        device=device,
        if_index=3,
        name="ge-0/0/1",
        description="Uplink",
        alias="Transit",
        if_type=6,
        speed_bps=1_000_000_000,
        mac_address="00:11:22:33:44:55",
    )
    client = _client_for_site(site)

    response = client.get(reverse("devices:device-overview", args=[device.pk]))
    hidden_response = client.get(
        reverse("devices:device-overview", args=[hidden_device.pk])
    )

    assert response.status_code == 200
    result = response.json()
    assert result["device"]["id"] == device.pk
    assert result["interfaces"] == [
        {
            "id": interface.pk,
            "ifIndex": 3,
            "name": "ge-0/0/1",
            "description": "Uplink",
            "alias": "Transit",
            "ifType": 6,
            "speedBps": 1_000_000_000,
            "macAddress": "00:11:22:33:44:55",
        }
    ]
    assert hidden_response.status_code == 404


def test_device_history_returns_gauges_and_signed_sensor_values() -> None:
    site = Site.objects.create(name="North")
    device = _device(site)
    client = _client_for_site(site)
    now = timezone.now()
    _sample(device, "deviceUp", 1, now - timedelta(minutes=5))
    _sample(device, "deviceUp", 0, now)
    _sample(device, "cpuUsagePercent", 45, now)
    _sample(device, "memoryUsagePercent", 72, now)
    _sample(device, "temperatureMilliCelsius.7", -1250, now)
    _sample(
        device,
        "ifOperStatus",
        1,
        now,
        interface=Interface.objects.create(device=device, if_index=1, name="eth0"),
    )

    response = client.get(reverse("devices:device-history", args=[device.pk]))

    assert response.status_code == 200
    result = response.json()
    assert result["range"] == "1h"
    series = {item["metric"]: item for item in result["series"]}
    assert series["deviceUp"]["points"][-1]["value"] == 0
    assert series["cpuUsagePercent"]["points"][-1]["value"] == 45
    assert series["memoryUsagePercent"]["points"][-1]["value"] == 72
    assert series["temperatureMilliCelsius.7"]["points"][-1]["value"] == -1.25
    assert "ifOperStatus" not in series


def test_interface_history_returns_rates_and_rejects_foreign_interface() -> None:
    site = Site.objects.create(name="North")
    device = _device(site)
    other_device = _device(site, name="Other router")
    interface = Interface.objects.create(device=device, if_index=1, name="eth0")
    other_interface = Interface.objects.create(
        device=other_device,
        if_index=1,
        name="eth0",
    )
    client = _client_for_site(site)
    now = timezone.now()
    previous = now - timedelta(minutes=1)
    _sample(device, "ifOperStatus", 1, previous, interface=interface)
    _sample(device, "ifOperStatus", 1, now, interface=interface)
    _sample(device, "ifHCInOctets", 1_000, previous, interface=interface)
    _sample(
        device,
        "ifHCInOctets",
        2_500,
        now,
        interface=interface,
        delta=1_500,
    )
    fallback_previous = previous - timedelta(minutes=2)
    fallback_current = previous - timedelta(minutes=1)
    _sample(device, "ifInOctets", 5_000, fallback_previous, interface=interface)
    _sample(
        device,
        "ifInOctets",
        7_000,
        fallback_current,
        interface=interface,
        delta=2_000,
    )
    _sample(device, "ifHCOutOctets", 2_000, previous, interface=interface)
    _sample(
        device,
        "ifHCOutOctets",
        5_000,
        now,
        interface=interface,
        delta=3_000,
    )
    _sample(device, "ifInErrors", 1, previous, interface=interface)
    _sample(device, "ifInErrors", 3, now, interface=interface, delta=2)
    _sample(device, "unrelatedMetric", 9, now, interface=interface)

    response = client.get(
        reverse("devices:device-history", args=[device.pk]),
        {"range": "6h", "interfaceId": interface.pk},
    )
    foreign_response = client.get(
        reverse("devices:device-history", args=[device.pk]),
        {"interfaceId": other_interface.pk},
    )

    assert response.status_code == 200
    result = response.json()
    assert result["range"] == "6h"
    series = {item["metric"]: item for item in result["series"]}
    assert series["inboundTraffic"]["unit"] == "Mbps"
    assert len(series["inboundTraffic"]["points"]) == 2
    assert series["inboundTraffic"]["points"][-1]["value"] == pytest.approx(0.0002)
    assert series["outboundTraffic"]["points"][-1]["value"] == pytest.approx(0.0004)
    assert series["inputErrors"]["points"][-1]["value"] == pytest.approx(2 / 60)
    assert series["ifOperStatus"]["points"][-1]["value"] == 1
    assert "unrelatedMetric" not in series
    assert foreign_response.status_code == 404


def test_interface_history_does_not_spike_after_counter_reset_or_wrap() -> None:
    site = Site.objects.create(name="North")
    device = _device(site)
    interface = Interface.objects.create(device=device, if_index=1, name="eth0")
    client = _client_for_site(site)
    start = timezone.now() - timedelta(minutes=6)

    _sample(
        device,
        "ifHCInOctets",
        4_000_000_000,
        start,
        interface=interface,
    )
    _sample(
        device,
        "ifHCInOctets",
        100,
        start + timedelta(minutes=1),
        interface=interface,
    )
    _sample(
        device,
        "ifHCInOctets",
        1_000,
        start + timedelta(minutes=2),
        interface=interface,
        delta=900,
    )
    _sample(
        device,
        "ifHCInOctets",
        (1 << 32) - 16,
        start + timedelta(minutes=3),
        interface=interface,
    )
    MetricSample.objects.create(
        device_id=device.pk,
        interface_id=interface.pk,
        metric="ifHCInOctets",
        value=10,
        delta_value=26,
        counter_bits=32,
        counter_wrapped=True,
        observed_at=start + timedelta(minutes=4),
    )

    response = client.get(
        reverse("devices:device-history", args=[device.pk]),
        {"interfaceId": interface.pk},
    )

    assert response.status_code == 200
    series = {item["metric"]: item for item in response.json()["series"]}
    traffic_points = series["inboundTraffic"]["points"]
    assert len(traffic_points) == 2
    assert traffic_points[0]["value"] == pytest.approx(0.00012)
    assert traffic_points[1]["value"] == pytest.approx(26 * 8 / 60 / 1_000_000)


def test_device_history_validates_range_and_requires_device_view() -> None:
    site = Site.objects.create(name="North")
    device = _device(site)
    client = _client_for_site(site)
    invalid_range = client.get(
        reverse("devices:device-history", args=[device.pk]),
        {"range": "90d"},
    )

    assert invalid_range.status_code == 400
    assert "range" in invalid_range.json()

    viewer = User.objects.create_user(
        username="viewer",
        password="Strong-unique-password-512!",
        role=UserRole.READ_ONLY_VIEWER,
    )
    viewer_client = Client()
    viewer_client.force_login(viewer)
    forbidden = viewer_client.get(reverse("devices:device-history", args=[device.pk]))
    assert forbidden.status_code == 403


def test_device_history_limits_each_series_to_720_points() -> None:
    site = Site.objects.create(name="North")
    device = _device(site)
    client = _client_for_site(site)
    now = timezone.now()
    MetricSample.objects.bulk_create(
        [
            MetricSample(
                device_id=device.pk,
                metric="cpuUsagePercent",
                value=index % 100,
                observed_at=now - timedelta(seconds=(720 - index) * 30),
            )
            for index in range(721)
        ]
    )

    response = client.get(
        reverse("devices:device-history", args=[device.pk]),
        {"range": "24h"},
    )

    assert response.status_code == 200
    points = response.json()["series"][0]["points"]
    assert len(points) == 720
    assert points[0]["value"] == 0
    assert points[-1]["value"] == 20
