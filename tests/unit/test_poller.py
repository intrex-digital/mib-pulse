import asyncio
import time
from types import SimpleNamespace

import pytest
from apps.accounts.models import Site
from apps.devices.models import Device
from collectors.poller import (
    DEVICE_UP_METRIC,
    IF_OPER_STATUS_OID,
    INTERFACE_OPER_STATUS_METRIC,
    SYS_UPTIME_OID,
    PollerService,
    load_active_devices,
    poll_device,
)
from collectors.snmp_client import SNMPTimeoutError, SNMPValue


def test_poll_cycle_isolates_failures_and_respects_concurrency() -> None:
    devices = [SimpleNamespace(pk=index) for index in range(5)]
    active = 0
    peak_active = 0

    async def load_devices() -> list[SimpleNamespace]:
        return devices

    async def poll(
        device: SimpleNamespace,
        *,
        collect_traffic: bool,
        collect_hardware: bool,
    ) -> None:
        assert isinstance(collect_traffic, bool)
        assert isinstance(collect_hardware, bool)
        nonlocal active, peak_active
        active += 1
        peak_active = max(peak_active, active)
        try:
            await asyncio.sleep(0)
            if device.pk == 2:
                raise TimeoutError("simulated device timeout")
        finally:
            active -= 1

    result = asyncio.run(
        PollerService(
            max_concurrent_polls=2,
            device_loader=load_devices,
            device_poll=poll,
        ).poll_once()
    )

    assert result.device_count == 5
    assert result.succeeded == 4
    assert result.failed == 1
    assert peak_active == 2


def test_slow_device_does_not_block_other_device_samples() -> None:
    slow_started = asyncio.Event()
    finish_slow_poll = asyncio.Event()
    fast_sample_written = asyncio.Event()
    written_device_ids: list[int] = []
    devices = [SimpleNamespace(pk=1), SimpleNamespace(pk=2)]

    class FakeWriter:
        async def write(self, sample: object) -> str:
            written_device_ids.append(sample.device_id)
            if sample.device_id == 2:
                fast_sample_written.set()
            return "1700000000000-0"

    async def load_devices() -> list[SimpleNamespace]:
        return devices

    async def poll(
        device: SimpleNamespace,
        *,
        collect_traffic: bool,
        collect_hardware: bool,
    ) -> list[object]:
        assert isinstance(collect_traffic, bool)
        assert isinstance(collect_hardware, bool)
        if device.pk == 1:
            slow_started.set()
            await finish_slow_poll.wait()
        else:
            await slow_started.wait()
        return [SimpleNamespace(device_id=device.pk, metric=DEVICE_UP_METRIC, value=1)]

    async def exercise() -> int:
        task = asyncio.create_task(
            PollerService(
                max_concurrent_polls=2,
                device_loader=load_devices,
                device_poll=poll,
                sample_writer=FakeWriter(),
            ).poll_once()
        )
        try:
            await asyncio.wait_for(fast_sample_written.wait(), timeout=1)
            assert written_device_ids == [2]
        finally:
            finish_slow_poll.set()
        return (await task).succeeded

    assert asyncio.run(exercise()) == 2


def test_poll_cycle_surfaces_device_load_failure(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def load_devices() -> list[SimpleNamespace]:
        raise OSError("database unavailable")

    result = asyncio.run(PollerService(device_loader=load_devices).poll_once())

    assert result.load_failed
    assert "Unable to load devices for poll cycle" in caplog.text
    assert caplog.records[0].failure_type == "OSError"


def test_scheduler_stops_cleanly_after_cycle() -> None:
    stop_event = asyncio.Event()
    cycles = 0

    async def load_devices() -> list[SimpleNamespace]:
        return [SimpleNamespace(pk=1)]

    async def poll(
        _: SimpleNamespace,
        *,
        collect_traffic: bool,
        collect_hardware: bool,
    ) -> None:
        assert isinstance(collect_traffic, bool)
        assert isinstance(collect_hardware, bool)
        nonlocal cycles
        cycles += 1
        stop_event.set()

    async def run() -> None:
        await PollerService(
            interval_seconds=60,
            device_loader=load_devices,
            device_poll=poll,
        ).run(stop_event)

    asyncio.run(run())
    assert cycles == 1


def test_scheduler_delays_after_an_overrun_instead_of_catching_up() -> None:
    stop_event = asyncio.Event()
    cycle_started_at: list[float] = []

    async def load_devices() -> list[SimpleNamespace]:
        return [SimpleNamespace(pk=1)]

    async def poll(
        _: SimpleNamespace,
        *,
        collect_traffic: bool,
        collect_hardware: bool,
    ) -> None:
        assert isinstance(collect_traffic, bool)
        assert isinstance(collect_hardware, bool)
        cycle_started_at.append(time.monotonic())
        await asyncio.sleep(0.02)
        if len(cycle_started_at) == 2:
            stop_event.set()

    async def run() -> None:
        await PollerService(
            interval_seconds=0.01,
            device_loader=load_devices,
            device_poll=poll,
        ).run(stop_event)

    asyncio.run(run())

    assert len(cycle_started_at) == 2
    assert cycle_started_at[1] - cycle_started_at[0] >= 0.025


@pytest.mark.django_db(transaction=True)
def test_load_active_devices_excludes_inactive_devices_and_sites() -> None:
    active_site = Site.objects.create(name="Active poll site")
    inactive_site = Site.objects.create(name="Inactive poll site", is_active=False)
    active_device = Device.objects.create(
        site=active_site,
        name="active-poll-device",
        management_address="192.0.2.31",
    )
    inactive_device = Device.objects.create(
        site=active_site,
        name="inactive-poll-device",
        management_address="192.0.2.32",
        is_active=False,
    )
    Device.objects.create(
        site=inactive_site,
        name="inactive-site-device",
        management_address="192.0.2.33",
    )

    devices = asyncio.run(load_active_devices())

    assert [device.pk for device in devices] == [active_device.pk]
    assert inactive_device.pk not in [device.pk for device in devices]


def test_poll_device_checks_sys_uptime(monkeypatch: pytest.MonkeyPatch) -> None:
    requested_oids: list[str] = []
    interfaces = [
        SimpleNamespace(pk=101, if_index=2),
        SimpleNamespace(pk=102, if_index=3),
    ]

    class FakeSNMPClient:
        def __init__(self, _: object) -> None:
            pass

        async def __aenter__(self) -> "FakeSNMPClient":
            return self

        async def __aexit__(self, *_: object) -> None:
            return None

        async def get(self, oid: str) -> SNMPValue:
            requested_oids.append(oid)
            return SNMPValue(oid, "12345")

        async def walk(self, oid: str, *, max_rows: int) -> list[SNMPValue]:
            assert max_rows > 0
            requested_oids.append(oid)
            return [
                SNMPValue(f"{oid}.2", "1"),
                SNMPValue(f"{oid}.3", "2"),
                SNMPValue(f"{oid}.4", "1"),
                SNMPValue(f"{oid}.2.1", "2"),
                SNMPValue(f"{oid}.3", "4"),
            ]

    monkeypatch.setattr("collectors.poller.SNMPClient", FakeSNMPClient)

    samples = asyncio.run(
        poll_device(
            SimpleNamespace(
                pk=1,
                interfaces=SimpleNamespace(all=lambda: interfaces),
            ),
            collect_traffic=False,
            collect_hardware=False,
        )
    )

    assert requested_oids == [SYS_UPTIME_OID, IF_OPER_STATUS_OID]
    assert [(sample.metric, sample.value) for sample in samples] == [
        (DEVICE_UP_METRIC, 1),
        (INTERFACE_OPER_STATUS_METRIC, 1),
        (INTERFACE_OPER_STATUS_METRIC, 0),
    ]
    assert [sample.interface_id for sample in samples[1:]] == [101, 102]


def test_poll_device_collects_hardware_metrics_on_requested_cycles(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def collect_hardware(
        _: object,
        *,
        device_id: int,
        observed_at: object,
    ) -> list[object]:
        return [SimpleNamespace(device_id=device_id, metric="cpuUsagePercent")]

    class FakeSNMPClient:
        def __init__(self, _: object) -> None:
            pass

        async def __aenter__(self) -> "FakeSNMPClient":
            return self

        async def __aexit__(self, *_: object) -> None:
            return None

        async def get(self, oid: str) -> SNMPValue:
            return SNMPValue(oid, "12345")

        async def walk(self, oid: str, *, max_rows: int) -> list[SNMPValue]:
            return []

    monkeypatch.setattr("collectors.poller.SNMPClient", FakeSNMPClient)
    monkeypatch.setattr("collectors.poller.collect_hardware_metrics", collect_hardware)

    samples = asyncio.run(
        poll_device(
            SimpleNamespace(pk=17, interfaces=SimpleNamespace(all=lambda: [])),
            collect_traffic=False,
            collect_hardware=True,
        )
    )

    assert [sample.metric for sample in samples] == [
        DEVICE_UP_METRIC,
        "cpuUsagePercent",
    ]


def test_poll_timeout_publishes_device_down_status() -> None:
    class FakeWriter:
        def __init__(self) -> None:
            self.samples = []

        async def write(self, sample: object) -> str:
            self.samples.append(sample)
            return "1700000000000-0"

    async def load_devices() -> list[SimpleNamespace]:
        return [SimpleNamespace(pk=7)]

    async def poll(
        _: SimpleNamespace,
        *,
        collect_traffic: bool,
        collect_hardware: bool,
    ) -> None:
        assert isinstance(collect_traffic, bool)
        assert isinstance(collect_hardware, bool)
        raise SNMPTimeoutError("timeout")

    writer = FakeWriter()
    result = asyncio.run(
        PollerService(
            device_loader=load_devices,
            device_poll=poll,
            sample_writer=writer,
        ).poll_once()
    )

    assert result.failed == 1
    assert len(writer.samples) == 1
    assert writer.samples[0].device_id == 7
    assert writer.samples[0].metric == DEVICE_UP_METRIC
    assert writer.samples[0].value == 0


def test_poll_cycle_publishes_collected_status_samples() -> None:
    class FakeWriter:
        def __init__(self) -> None:
            self.samples = []

        async def write(self, sample: object) -> str:
            self.samples.append(sample)
            return "1700000000000-0"

    async def load_devices() -> list[SimpleNamespace]:
        return [SimpleNamespace(pk=7)]

    async def poll(
        _: SimpleNamespace,
        *,
        collect_traffic: bool,
        collect_hardware: bool,
    ) -> list[object]:
        assert isinstance(collect_traffic, bool)
        assert isinstance(collect_hardware, bool)
        return [
            SimpleNamespace(metric=DEVICE_UP_METRIC, value=1),
            SimpleNamespace(metric=INTERFACE_OPER_STATUS_METRIC, value=0),
        ]

    writer = FakeWriter()
    result = asyncio.run(
        PollerService(
            device_loader=load_devices,
            device_poll=poll,
            sample_writer=writer,
        ).poll_once()
    )

    assert result.succeeded == 1
    assert [sample.metric for sample in writer.samples] == [
        DEVICE_UP_METRIC,
        INTERFACE_OPER_STATUS_METRIC,
    ]


def test_poll_device_collects_high_capacity_and_fallback_counters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    interfaces = [
        SimpleNamespace(pk=101, if_index=2),
        SimpleNamespace(pk=102, if_index=3),
    ]
    columns = {
        "1.3.6.1.2.1.2.2.1.8": [(2, "1"), (3, "2")],
        "1.3.6.1.2.1.31.1.1.1.6": [(2, "5000000000")],
        "1.3.6.1.2.1.31.1.1.1.10": [(2, "4000000000")],
        "1.3.6.1.2.1.2.2.1.10": [(2, "99"), (3, "200")],
        "1.3.6.1.2.1.2.2.1.16": [(2, "88"), (3, "300")],
    }
    columns.update(
        {
            oid: [(2, str(index)), (3, str(index + 10))]
            for index, oid in enumerate(
                (
                    "1.3.6.1.2.1.2.2.1.14",
                    "1.3.6.1.2.1.2.2.1.20",
                    "1.3.6.1.2.1.2.2.1.13",
                    "1.3.6.1.2.1.2.2.1.19",
                ),
                start=1,
            )
        }
    )

    class FakeSNMPClient:
        def __init__(self, _: object) -> None:
            pass

        async def __aenter__(self) -> "FakeSNMPClient":
            return self

        async def __aexit__(self, *_: object) -> None:
            return None

        async def get(self, oid: str) -> SNMPValue:
            assert oid == SYS_UPTIME_OID
            return SNMPValue(oid, "12345")

        async def walk(self, oid: str, *, max_rows: int) -> list[SNMPValue]:
            assert max_rows > 0
            return [
                SNMPValue(f"{oid}.{if_index}", value)
                for if_index, value in columns.get(oid, [])
            ]

    monkeypatch.setattr("collectors.poller.SNMPClient", FakeSNMPClient)

    samples = asyncio.run(
        poll_device(
            SimpleNamespace(
                pk=1,
                interfaces=SimpleNamespace(all=lambda: interfaces),
            )
        )
    )
    counters = {
        (sample.interface_id, sample.metric): sample
        for sample in samples
        if sample.counter_bits is not None
    }

    assert counters[(101, "ifHCInOctets")].value == 5_000_000_000
    assert counters[(101, "ifHCInOctets")].counter_bits == 64
    assert (101, "ifInOctets") not in counters
    assert counters[(102, "ifInOctets")].value == 200
    assert counters[(102, "ifInOctets")].counter_bits == 32
    assert counters[(102, "ifOutOctets")].value == 300
    assert counters[(101, "ifInErrors")].sys_uptime == 12345
    assert counters[(102, "ifOutDiscards")].value == 14
    assert {
        "ifInErrors",
        "ifOutErrors",
        "ifInDiscards",
        "ifOutDiscards",
    }.issubset({metric for interface_id, metric in counters if interface_id == 101})


def test_traffic_counters_are_sampled_at_the_configured_interval() -> None:
    traffic_polls: list[bool] = []
    hardware_polls: list[bool] = []

    async def load_devices() -> list[SimpleNamespace]:
        return [SimpleNamespace(pk=1)]

    async def poll(
        _: SimpleNamespace,
        *,
        collect_traffic: bool,
        collect_hardware: bool,
    ) -> list[object]:
        traffic_polls.append(collect_traffic)
        hardware_polls.append(collect_hardware)
        return []

    async def exercise() -> None:
        service = PollerService(
            traffic_interval_seconds=0.02,
            hardware_interval_seconds=0.05,
            device_loader=load_devices,
            device_poll=poll,
        )
        await service.poll_once()
        await service.poll_once()
        await asyncio.sleep(0.03)
        await service.poll_once()
        await asyncio.sleep(0.03)
        await service.poll_once()

    asyncio.run(exercise())

    assert traffic_polls == [True, False, True, True]
    assert hardware_polls == [True, False, False, True]
