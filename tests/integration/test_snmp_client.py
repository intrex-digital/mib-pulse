import asyncio
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
from apps.accounts.models import Site
from apps.devices.models import Device, SNMPVersion
from collectors.device_discovery import DeviceDiscovery, discover_device
from collectors.snmp_client import (
    SNMPClient,
    SNMPConfigurationError,
    SNMPTimeoutError,
    SNMPWalkLimitError,
)
from collectors.trap_receiver import _load_device_engine_id
from cryptography.fernet import Fernet
from pysnmp.carrier.asyncio.dgram import udp
from pysnmp.entity import config
from pysnmp.entity.engine import SnmpEngine
from pysnmp.entity.rfc3413 import cmdrsp, context
from pysnmp.hlapi.v3arch.asyncio import (
    usmAesCfb128Protocol,
    usmHMAC192SHA256AuthProtocol,
)

SYS_DESCR_OID = "1.3.6.1.2.1.1.1.0"
SYSTEM_OID = "1.3.6.1.2.1.1"
AUTH_KEY = "sim-auth-key-123"
PRIVACY_KEY = "sim-privacy-key-123"


@pytest.fixture
def device_encryption_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "DEVICE_CREDENTIAL_ENCRYPTION_KEY",
        Fernet.generate_key().decode("ascii"),
    )


@asynccontextmanager
async def simulated_device(
    sock: socket.socket,
    version: str,
) -> AsyncIterator[None]:
    engine = SnmpEngine(
        snmpEngineID=b"\x80\x00\x13\x70\x01\x01\x02\x03\x04\x05\x06\x07"
    )
    config.add_transport(
        engine,
        udp.DOMAIN_NAME,
        udp.UdpTransport().open_server_mode(sock=sock),
    )
    if version == SNMPVersion.V2C:
        config.add_v1_system(engine, "sim-community", "test-community")
        config.add_vacm_user(
            engine,
            2,
            "sim-community",
            "noAuthNoPriv",
            readSubTree=(1, 3, 6, 1, 2, 1),
        )
    else:
        config.add_v3_user(
            engine,
            "sim-poller",
            authProtocol=usmHMAC192SHA256AuthProtocol,
            authKey=AUTH_KEY,
            privProtocol=usmAesCfb128Protocol,
            privKey=PRIVACY_KEY,
        )
        config.add_vacm_user(
            engine,
            3,
            "sim-poller",
            "authPriv",
            readSubTree=(1, 3, 6, 1),
        )

    snmp_context = context.SnmpContext(engine)
    cmdrsp.GetCommandResponder(engine, snmp_context)
    cmdrsp.NextCommandResponder(engine, snmp_context)
    engine.transport_dispatcher.job_started(1)
    try:
        yield
    finally:
        engine.close_dispatcher()


def _device(
    *,
    address: str,
    port: int,
    version: str,
    name: str,
) -> Device:
    site = Site.objects.create(name=f"{name} site")
    fields: dict[str, object] = {
        "site": site,
        "name": name,
        "management_address": address,
        "snmp_version": version,
        "snmp_port": port,
    }
    if version == SNMPVersion.V2C:
        fields["snmp_community"] = "test-community"
    else:
        fields.update(
            {
                "snmp_username": "sim-poller",
                "snmp_auth_protocol": "sha256",
                "snmp_auth_key": AUTH_KEY,
                "snmp_privacy_protocol": "aes128",
                "snmp_privacy_key": PRIVACY_KEY,
            }
        )
    return Device.objects.create(**fields)


def _bound_loopback_socket() -> tuple[socket.socket, int]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    sock.setblocking(False)
    return sock, sock.getsockname()[1]


@pytest.mark.django_db
def test_v2c_get_and_walk_against_loopback_simulated_device(
    device_encryption_key: None,
) -> None:
    sock, port = _bound_loopback_socket()
    device = _device(
        address="127.0.0.1",
        port=port,
        version=SNMPVersion.V2C,
        name="simulated-v2c",
    )

    async def exercise() -> tuple[str, list[str]]:
        async with simulated_device(sock, SNMPVersion.V2C):
            async with SNMPClient(device, timeout=0.2, retries=0) as client:
                scalar = await client.get(SYS_DESCR_OID)
                rows = await client.walk(SYSTEM_OID, max_rows=100)
        return scalar.value, [row.oid for row in rows]

    try:
        description, walked_oids = asyncio.run(exercise())
    finally:
        sock.close()

    assert "PySNMP engine version" in description
    assert SYS_DESCR_OID in walked_oids


@pytest.mark.django_db
def test_discovery_uses_generic_template_with_loopback_simulated_device(
    device_encryption_key: None,
) -> None:
    sock, port = _bound_loopback_socket()
    device = _device(
        address="127.0.0.1",
        port=port,
        version=SNMPVersion.V2C,
        name="simulated-discovery",
    )

    async def exercise() -> DeviceDiscovery:
        async with simulated_device(sock, SNMPVersion.V2C):
            return await discover_device(device)

    try:
        result = asyncio.run(exercise())
    finally:
        sock.close()

    assert result.sys_object_id
    assert result.template_id == "generic-if-mib"
    assert result.device_type == "unknown"


@pytest.mark.django_db
def test_v3_auth_priv_get_against_loopback_simulated_device(
    device_encryption_key: None,
) -> None:
    sock, port = _bound_loopback_socket()
    device = _device(
        address="127.0.0.1",
        port=port,
        version=SNMPVersion.V3,
        name="simulated-v3",
    )

    async def exercise() -> tuple[str, list[str]]:
        async with simulated_device(sock, SNMPVersion.V3):
            async with SNMPClient(device, timeout=0.2, retries=0) as client:
                scalar = await client.get(SYS_DESCR_OID)
                rows = await client.walk(SYSTEM_OID, max_rows=100)
        return scalar.value, [row.oid for row in rows]

    try:
        description, walked_oids = asyncio.run(exercise())
    finally:
        sock.close()

    assert "PySNMP engine version" in description
    assert SYS_DESCR_OID in walked_oids


@pytest.mark.django_db
def test_trap_receiver_reads_v3_device_engine_id(
    device_encryption_key: None,
) -> None:
    sock, port = _bound_loopback_socket()
    device = _device(
        address="127.0.0.1",
        port=port,
        version=SNMPVersion.V3,
        name="trap-v3-engine-id",
    )

    async def read_engine_id() -> bytes:
        async with simulated_device(sock, SNMPVersion.V3):
            return await _load_device_engine_id(device)

    try:
        engine_id = asyncio.run(read_engine_id())
    finally:
        sock.close()

    assert engine_id == bytes.fromhex("800013700101020304050607")


@pytest.mark.django_db
def test_walk_limit_is_enforced_against_simulated_device(
    device_encryption_key: None,
) -> None:
    sock, port = _bound_loopback_socket()
    device = _device(
        address="127.0.0.1",
        port=port,
        version=SNMPVersion.V2C,
        name="simulated-walk-limit",
    )

    async def exercise() -> None:
        async with simulated_device(sock, SNMPVersion.V2C):
            async with SNMPClient(device, timeout=0.2, retries=0) as client:
                await client.walk(SYSTEM_OID, max_rows=1)

    try:
        with pytest.raises(SNMPWalkLimitError):
            asyncio.run(exercise())
    finally:
        sock.close()


@pytest.mark.django_db
def test_unresponsive_loopback_target_reports_sanitized_timeout(
    device_encryption_key: None,
) -> None:
    sock, port = _bound_loopback_socket()
    device = _device(
        address="127.0.0.1",
        port=port,
        version=SNMPVersion.V2C,
        name="simulated-unresponsive",
    )

    async def exercise() -> None:
        async with SNMPClient(device, timeout=0.02, retries=0) as client:
            await client.get(SYS_DESCR_OID)

    try:
        with pytest.raises(SNMPTimeoutError) as error:
            asyncio.run(exercise())
    finally:
        sock.close()

    assert "test-community" not in str(error.value)
    assert "timed out" in str(error.value)


@pytest.mark.django_db
def test_wrong_v2c_community_is_reported_without_leaking_the_secret(
    device_encryption_key: None,
) -> None:
    sock, port = _bound_loopback_socket()
    device = _device(
        address="127.0.0.1",
        port=port,
        version=SNMPVersion.V2C,
        name="simulated-wrong-community",
    )
    device.snmp_community = "wrong-test-community"
    device.save()

    async def exercise() -> None:
        async with simulated_device(sock, SNMPVersion.V2C):
            async with SNMPClient(device, timeout=0.02, retries=0) as client:
                await client.get(SYS_DESCR_OID)

    try:
        with pytest.raises(SNMPTimeoutError) as error:
            asyncio.run(exercise())
    finally:
        sock.close()

    assert "wrong-test-community" not in str(error.value)
    assert "credentials" in str(error.value)


@pytest.mark.django_db
def test_v3_auth_key_without_protocol_is_rejected(
    device_encryption_key: None,
) -> None:
    site = Site.objects.create(name="invalid v3 site")
    device = Device.objects.create(
        site=site,
        name="invalid-v3",
        management_address="192.0.2.20",
        snmp_version=SNMPVersion.V3,
        snmp_username="sim-poller",
        snmp_auth_key=AUTH_KEY,
    )

    with pytest.raises(
        SNMPConfigurationError,
        match="authentication requires an authentication protocol",
    ):
        SNMPClient(device)
