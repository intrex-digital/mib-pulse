import asyncio
import json
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from apps.accounts.models import Site
from apps.devices.models import Device, SNMPVersion
from collectors.trap_receiver import (
    MAX_PENDING_TRAPS,
    RAW_TRAP_STREAM,
    TRAP_OID,
    TrapNotification,
    TrapRateLimiter,
    TrapReceiver,
    TrapStreamWriter,
    _build_notification,
)
from cryptography.fernet import Fernet
from pysnmp.entity.engine import SnmpEngine
from pysnmp.hlapi.v3arch.asyncio import (
    CommunityData,
    ContextData,
    ObjectIdentity,
    ObjectType,
    UdpTransportTarget,
    UsmUserData,
    send_notification,
    usmAesCfb128Protocol,
    usmHMACSHAAuthProtocol,
)
from pysnmp.proto import rfc1905
from pysnmp.proto.rfc1902 import OctetString


class MemoryStream:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, str]]] = []

    async def xadd(self, name: str, fields: dict[str, str]) -> str:
        self.events.append((name, fields))
        return "1-0"


def test_notification_stream_fields_are_bounded_and_versioned() -> None:
    notification = TrapNotification(
        device_id=7,
        source_address="192.0.2.10",
        snmp_version="v2c",
        trap_oid="1.3.6.1.6.3.1.1.5.3",
        received_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        varbinds=(
            (TRAP_OID, "1.3.6.1.6.3.1.1.5.3"),
            ("1.3.6.1.2.1.1.5.0", "<script>alert('x')</script>"),
        ),
    )

    fields = notification.as_stream_fields()

    assert fields["schema_version"] == "1"
    assert fields["device_id"] == "7"
    assert fields["snmp_version"] == "v2c"
    assert json.loads(fields["varbinds"]) == [
        {"oid": TRAP_OID, "value": "1.3.6.1.6.3.1.1.5.3"},
        {"oid": "1.3.6.1.2.1.1.5.0", "value": "<script>alert('x')</script>"},
    ]


def test_stream_writer_publishes_to_the_durable_trap_stream() -> None:
    client = MemoryStream()
    notification = TrapNotification(
        device_id=7,
        source_address="192.0.2.10",
        snmp_version="v1",
        trap_oid="1.3.6.1.6.3.1.1.5.3",
        received_at=datetime.now(timezone.utc),
        varbinds=((TRAP_OID, "1.3.6.1.6.3.1.1.5.3"),),
    )

    entry_id = asyncio.run(TrapStreamWriter(client).write(notification))

    assert entry_id == "1-0"
    assert client.events[0][0] == RAW_TRAP_STREAM


def test_rate_limiter_enforces_per_device_rate_and_refills() -> None:
    limiter = TrapRateLimiter(rate_per_minute=60, burst=2)

    assert limiter.allow(3, now=0)
    assert limiter.allow(3, now=0)
    assert not limiter.allow(3, now=0.5)
    assert limiter.allow(3, now=1)


def test_notification_parser_rejects_missing_trap_oid_and_oversized_varbinds() -> None:
    with pytest.raises(ValueError, match="missing its trap OID"):
        _build_notification(
            device_id=3,
            source_address="192.0.2.10",
            security_model=2,
            varbinds=(("1.3.6.1.2.1.1.1.0", "device"),),
        )

    with pytest.raises(ValueError, match="invalid varbind"):
        _build_notification(
            device_id=3,
            source_address="192.0.2.10",
            security_model=2,
            varbinds=((TRAP_OID, "1.3.6.1.6.3.1.1.5.3"), ("1.3", "x" * 1025)),
        )


@pytest.mark.django_db
def test_receiver_accepts_only_registered_source_and_authenticated_principal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "DEVICE_CREDENTIAL_ENCRYPTION_KEY", Fernet.generate_key().decode()
    )
    site = Site.objects.create(name="North")
    device = Device.objects.create(
        site=site,
        name="Router",
        management_address="192.0.2.10",
        snmp_community="private",
    )
    receiver = TrapReceiver(TrapStreamWriter(MemoryStream()))
    receiver._devices_by_id = {device.pk: device}
    receiver._device_ids_by_address = {"192.0.2.10": {device.pk}}
    engine = SimpleNamespace(
        message_dispatcher=SimpleNamespace(
            get_transport_info=Mock(
                return_value=((1, 3, 6, 1, 6, 1, 1), ("192.0.2.10", 20000))
            )
        )
    )
    varbinds = (
        (
            SimpleNamespace(prettyPrint=lambda: TRAP_OID),
            SimpleNamespace(prettyPrint=lambda: "1.3.6.1.6.3.1.1.5.3"),
        ),
    )
    receiver._security_by_transport[("192.0.2.10", 20000)] = (str(device.pk), 2)

    receiver._receive_notification(engine, 1, None, None, varbinds)

    accepted = receiver._queue.get_nowait()
    assert accepted.device_id == device.pk
    assert accepted.snmp_version == "v2c"

    engine.message_dispatcher.get_transport_info.return_value = (
        (1, 3, 6, 1, 6, 1, 1),
        ("198.51.100.20", 20000),
    )
    receiver._security_by_transport[("198.51.100.20", 20000)] = (str(device.pk), 2)
    receiver._receive_notification(engine, 2, None, None, varbinds)
    assert receiver._queue.empty()

    engine.message_dispatcher.get_transport_info.return_value = (
        (1, 3, 6, 1, 6, 1, 1),
        ("192.0.2.10", 20000),
    )
    receiver._security_by_transport[("192.0.2.10", 20000)] = ("9999", 2)
    receiver._receive_notification(engine, 3, None, None, varbinds)
    assert receiver._queue.empty()


@pytest.mark.django_db
def test_receiver_accepts_simulated_v2c_and_v3_notifications(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "DEVICE_CREDENTIAL_ENCRYPTION_KEY", Fernet.generate_key().decode()
    )
    site = Site.objects.create(name="North")
    v2_device = Device.objects.create(
        site=site,
        name="V2 router",
        management_address="127.0.0.1",
        snmp_community="private",
    )
    v3_device = Device.objects.create(
        site=Site.objects.create(name="South"),
        name="V3 router",
        management_address="127.0.0.1",
        snmp_version=SNMPVersion.V3,
        snmp_username="trap-user",
        snmp_auth_protocol="sha",
        snmp_privacy_protocol="aes128",
    )
    v3_device.snmp_auth_key = "auth-passphrase"
    v3_device.snmp_privacy_key = "privacy-passphrase"
    v3_device.save()
    events: list[TrapNotification] = []
    v3_engine_id = bytes.fromhex("800013700101020304050607")

    class TestWriter:
        async def write(self, notification: TrapNotification) -> str:
            events.append(notification)
            return "1-0"

    async def send_to_receiver() -> None:
        async def load_devices() -> list[Device]:
            return [v2_device, v3_device]

        async def load_engine_id(_: Device) -> bytes:
            return v3_engine_id

        stop_event = asyncio.Event()
        receiver = TrapReceiver(
            TestWriter(),
            listen_address="127.0.0.1",
            listen_port=0,
            device_loader=load_devices,
            engine_id_loader=load_engine_id,
            refresh_interval_seconds=60,
        )
        receiver_task = asyncio.create_task(receiver.run(stop_event))
        try:
            for _ in range(100):
                if receiver.bound_address is not None:
                    break
                await asyncio.sleep(0.01)
            assert receiver.bound_address is not None
            target = await UdpTransportTarget.create(
                receiver.bound_address,
                timeout=1,
                retries=0,
            )
            trap_oid = ObjectType(
                ObjectIdentity(TRAP_OID),
                "1.3.6.1.6.3.1.1.5.3",
            )
            v2_result = await send_notification(
                SnmpEngine(),
                CommunityData("private", mpModel=1),
                target,
                ContextData(),
                "trap",
                trap_oid,
            )
            assert v2_result[0] is None
            v3_sender = SnmpEngine(snmpEngineID=OctetString(v3_engine_id))
            v3_auth = UsmUserData(
                "trap-user",
                authKey="auth-passphrase",
                privKey="privacy-passphrase",
                authProtocol=usmHMACSHAAuthProtocol,
                privProtocol=usmAesCfb128Protocol,
            )
            v3_trap_result = await send_notification(
                v3_sender,
                v3_auth,
                target,
                ContextData(),
                "trap",
                trap_oid,
            )
            assert v3_trap_result[0] is None
            v3_result = await send_notification(
                v3_sender,
                v3_auth,
                target,
                ContextData(),
                "inform",
                trap_oid,
            )
            assert v3_result[0] is None
            await asyncio.wait_for(receiver._queue.join(), timeout=2)
        finally:
            stop_event.set()
            await asyncio.wait_for(receiver_task, timeout=5)

    asyncio.run(send_to_receiver())

    assert [(event.device_id, event.snmp_version) for event in events] == [
        (v2_device.pk, "v2c"),
        (v3_device.pk, "v3"),
        (v3_device.pk, "v3"),
    ]


def test_receiver_queue_limit_is_finite() -> None:
    receiver = TrapReceiver(
        TrapStreamWriter(MemoryStream()), max_pending=MAX_PENDING_TRAPS
    )

    assert receiver._queue.maxsize == 1000


def test_receiver_rejects_non_finite_device_refresh_interval() -> None:
    with pytest.raises(ValueError, match="positive finite"):
        TrapReceiver(
            TrapStreamWriter(MemoryStream()),
            refresh_interval_seconds=float("nan"),
        )


def test_receiver_does_not_cache_security_context_for_non_notifications() -> None:
    receiver = TrapReceiver(TrapStreamWriter(MemoryStream()))

    receiver._capture_security_context(
        SnmpEngine(),
        "rfc3412.prepareDataElements:confirmed",
        {
            "transportAddress": ("192.0.2.10", 20000),
            "securityName": "user",
            "securityModel": 3,
            "pdu": rfc1905.GetRequestPDU(),
        },
        None,
    )

    assert receiver._security_by_transport == {}
