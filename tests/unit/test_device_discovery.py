import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from apps.accounts.models import Site
from apps.devices.models import Device, Interface, SNMPVersion
from collectors.device_discovery import (
    DeviceDiscoveryError,
    discover_device,
    persist_device_discovery,
)
from collectors.device_templates import (
    DEFAULT_TEMPLATE_DIRECTORY,
    DeviceTemplateError,
    DeviceTemplateRegistry,
)
from collectors.snmp_client import (
    MAX_WALK_RESPONSE_BYTES,
    SNMPClient,
    SNMPValue,
    SNMPWalkLimitError,
)
from cryptography.fernet import Fernet

SYS_OBJECT_ID_OID = "1.3.6.1.2.1.1.2.0"
SYS_DESCR_OID = "1.3.6.1.2.1.1.1.0"
IF_INDEX_OID = "1.3.6.1.2.1.2.2.1.1"
IF_NAME_OID = "1.3.6.1.2.1.31.1.1.1.1"
IF_DESCR_OID = "1.3.6.1.2.1.2.2.1.2"
IF_ALIAS_OID = "1.3.6.1.2.1.31.1.1.1.18"
IF_TYPE_OID = "1.3.6.1.2.1.2.2.1.3"
IF_SPEED_OID = "1.3.6.1.2.1.2.2.1.5"
IF_HIGH_SPEED_OID = "1.3.6.1.2.1.31.1.1.1.15"
IF_PHYS_ADDRESS_OID = "1.3.6.1.2.1.2.2.1.6"


@pytest.fixture
def device_encryption_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "DEVICE_CREDENTIAL_ENCRYPTION_KEY",
        Fernet.generate_key().decode("ascii"),
    )


def _template(
    *,
    template_id: str,
    prefixes: list[str],
    fallback: bool,
    vendor: str,
    model: str,
    device_type: str,
) -> dict[str, object]:
    return {
        "id": template_id,
        "sysObjectIdPrefixes": prefixes,
        "fallback": fallback,
        "vendor": vendor,
        "model": model,
        "deviceType": device_type,
        "interfaceOids": {
            "index": IF_INDEX_OID,
            "name": IF_NAME_OID,
            "description": IF_DESCR_OID,
            "alias": IF_ALIAS_OID,
            "type": IF_TYPE_OID,
            "speed": IF_SPEED_OID,
            "highSpeed": IF_HIGH_SPEED_OID,
            "physicalAddress": IF_PHYS_ADDRESS_OID,
        },
    }


def _write_template(directory: Path, payload: dict[str, object]) -> None:
    (directory / f"{payload['id']}.json").write_text(
        json.dumps(payload),
        encoding="utf-8",
    )


def _template_registry(tmp_path: Path) -> DeviceTemplateRegistry:
    _write_template(
        tmp_path,
        _template(
            template_id="fallback",
            prefixes=[],
            fallback=True,
            vendor="Unknown",
            model="Unknown",
            device_type="unknown",
        ),
    )
    return DeviceTemplateRegistry.from_directory(tmp_path)


class FakeSNMPClient:
    def __init__(self, device: Device) -> None:
        self.device = device

    async def __aenter__(self) -> "FakeSNMPClient":
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    async def get(self, oid: str) -> SNMPValue:
        values = {
            SYS_OBJECT_ID_OID: "1.3.6.1.4.1.9999.1.4",
            SYS_DESCR_OID: "Simulated router firmware",
        }
        return SNMPValue(oid, values[oid])

    async def walk(self, oid: str, *, max_rows: int) -> list[SNMPValue]:
        values = {
            IF_INDEX_OID: ["1", "2"],
            IF_NAME_OID: ["xe-0/0/0", ""],
            IF_DESCR_OID: ["port one", "port two"],
            IF_ALIAS_OID: ["uplink", ""],
            IF_TYPE_OID: ["6", "6"],
            IF_SPEED_OID: ["1000000000", "0"],
            IF_HIGH_SPEED_OID: ["1000", "0"],
            IF_PHYS_ADDRESS_OID: ["0x001122334455", ""],
        }
        return [
            SNMPValue(f"{oid}.{index}", value)
            for index, value in enumerate(values[oid], start=1)
        ][:max_rows]


class FakePrintedValue:
    def __init__(self, value: str) -> None:
        self.value = value

    def prettyPrint(self) -> str:
        return self.value


@pytest.mark.django_db
def test_snmp_walk_response_size_is_bounded(
    device_encryption_key: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    device = Device.objects.create(
        site=Site.objects.create(name="Walk size site"),
        name="walk-size-device",
        management_address="192.0.2.14",
        snmp_version=SNMPVersion.V2C,
        snmp_community="simulated-community",
    )
    client = SNMPClient(device)

    async def fake_transport_target() -> object:
        return object()

    async def fake_walk_cmd(
        *_: object,
        **__: object,
    ) -> AsyncIterator[
        tuple[None, int, int, tuple[tuple[FakePrintedValue, FakePrintedValue], ...]]
    ]:
        yield (
            None,
            0,
            0,
            (
                (
                    FakePrintedValue("1.3.6.1.2.1.1.1.0"),
                    FakePrintedValue("x" * (MAX_WALK_RESPONSE_BYTES + 1)),
                ),
            ),
        )

    monkeypatch.setattr(client, "_transport_target", fake_transport_target)
    monkeypatch.setattr("collectors.snmp_client.walk_cmd", fake_walk_cmd)

    async def exercise() -> None:
        async with client:
            await client.walk("1.3.6.1.2.1.1", max_rows=1)

    with pytest.raises(SNMPWalkLimitError, match="response-size limit"):
        asyncio.run(exercise())


@pytest.mark.django_db
def test_discovery_matches_longest_sys_object_id_prefix_and_maps_interfaces(
    device_encryption_key: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _write_template(
        tmp_path,
        _template(
            template_id="fallback",
            prefixes=[],
            fallback=True,
            vendor="Unknown",
            model="Unknown",
            device_type="unknown",
        ),
    )
    _write_template(
        tmp_path,
        _template(
            template_id="vendor-family",
            prefixes=["1.3.6.1.4.1.9999"],
            fallback=False,
            vendor="Acme",
            model="Family",
            device_type="router",
        ),
    )
    _write_template(
        tmp_path,
        _template(
            template_id="vendor-model",
            prefixes=["1.3.6.1.4.1.9999.1"],
            fallback=False,
            vendor="Acme",
            model="Specific",
            device_type="router",
        ),
    )
    registry = DeviceTemplateRegistry.from_directory(tmp_path)
    assert registry.resolve("1.3.6.1.4.1.99999.1").template_id == "fallback"
    monkeypatch.setattr(
        "collectors.device_discovery.SNMPClient",
        FakeSNMPClient,
    )
    device = Device.objects.create(
        site=Site.objects.create(name="Discovery site"),
        name="simulated-discovery",
        management_address="192.0.2.10",
        snmp_version=SNMPVersion.V2C,
        snmp_community="simulated-community",
    )

    result = asyncio.run(discover_device(device, templates=registry))

    assert result.sys_object_id == "1.3.6.1.4.1.9999.1.4"
    assert result.system_description == "Simulated router firmware"
    assert result.template_id == "vendor-model"
    assert (result.vendor, result.model, result.device_type) == (
        "Acme",
        "Specific",
        "router",
    )
    assert len(result.interfaces) == 2
    first, second = result.interfaces
    assert (first.if_index, first.name, first.description, first.alias) == (
        1,
        "xe-0/0/0",
        "port one",
        "uplink",
    )
    assert (first.if_type, first.speed_bps, first.mac_address) == (
        6,
        1_000_000_000,
        "00:11:22:33:44:55",
    )
    assert (second.if_index, second.name, second.speed_bps) == (2, "port two", None)


@pytest.mark.django_db
def test_unmatched_sys_object_id_uses_generic_template(
    device_encryption_key: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    registry = _template_registry(tmp_path)
    monkeypatch.setattr(
        "collectors.device_discovery.SNMPClient",
        FakeSNMPClient,
    )
    device = Device.objects.create(
        site=Site.objects.create(name="Unknown device site"),
        name="unknown-device",
        management_address="192.0.2.11",
        snmp_version=SNMPVersion.V2C,
        snmp_community="simulated-community",
    )

    result = asyncio.run(discover_device(device, templates=registry))

    assert result.template_id == "fallback"
    assert (result.vendor, result.model, result.device_type) == (
        "Unknown",
        "Unknown",
        "unknown",
    )
    assert len(result.interfaces) == 2


@pytest.mark.django_db
def test_discovery_persistence_upserts_metadata_and_keeps_unseen_interfaces(
    device_encryption_key: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    registry = _template_registry(tmp_path)
    monkeypatch.setattr(
        "collectors.device_discovery.SNMPClient",
        FakeSNMPClient,
    )
    device = Device.objects.create(
        site=Site.objects.create(name="Persist discovery site"),
        name="persist-discovery",
        management_address="192.0.2.12",
        snmp_version=SNMPVersion.V2C,
        snmp_community="simulated-community",
    )
    retained = Interface.objects.create(
        device=device,
        if_index=99,
        name="previously-discovered",
    )
    result = asyncio.run(discover_device(device, templates=registry))

    updated = persist_device_discovery(device, result)

    assert updated.sys_object_id == result.sys_object_id
    assert updated.system_description == result.system_description
    assert updated.discovery_template == "fallback"
    assert (updated.vendor, updated.model, updated.device_type) == (
        "Unknown",
        "Unknown",
        "unknown",
    )
    assert list(
        updated.interfaces.filter(if_index__in=(1, 2)).values_list(
            "if_index",
            "name",
            "speed_bps",
        )
    ) == [(1, "xe-0/0/0", 1_000_000_000), (2, "port two", None)]
    assert Interface.objects.filter(pk=retained.pk).exists()


def test_default_templates_load_and_invalid_template_fails_explicitly(
    tmp_path: Path,
) -> None:
    registry = DeviceTemplateRegistry.from_directory(DEFAULT_TEMPLATE_DIRECTORY)
    assert registry.resolve("1.3.6.1.4.1.9999.1").template_id == "generic-if-mib"

    (tmp_path / "broken.json").write_text("{", encoding="utf-8")
    with pytest.raises(DeviceTemplateError, match="Could not read device template"):
        DeviceTemplateRegistry.from_directory(tmp_path)


@pytest.mark.django_db
def test_malformed_interface_oid_aborts_discovery_without_saving_partial_data(
    device_encryption_key: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    class MalformedClient(FakeSNMPClient):
        async def walk(self, oid: str, *, max_rows: int) -> list[SNMPValue]:
            if oid == IF_INDEX_OID:
                return [SNMPValue(f"{oid}.not-an-index", "1")]
            return await super().walk(oid, max_rows=max_rows)

    registry = _template_registry(tmp_path)
    monkeypatch.setattr(
        "collectors.device_discovery.SNMPClient",
        MalformedClient,
    )
    device = Device.objects.create(
        site=Site.objects.create(name="Malformed discovery site"),
        name="malformed-device",
        management_address="192.0.2.13",
        snmp_version=SNMPVersion.V2C,
        snmp_community="simulated-community",
    )

    with pytest.raises(DeviceDiscoveryError, match="invalid interface index"):
        asyncio.run(discover_device(device, templates=registry))

    device.refresh_from_db()
    assert device.sys_object_id == ""
    assert not device.interfaces.exists()
