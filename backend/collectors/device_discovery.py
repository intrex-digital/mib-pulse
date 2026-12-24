import re
from dataclasses import dataclass

from apps.devices.models import Device, Interface
from django.db import transaction

from collectors.device_templates import (
    DeviceTemplate,
    DeviceTemplateRegistry,
    load_default_device_templates,
)
from collectors.snmp_client import SNMPClient, SNMPValue

SYS_OBJECT_ID_OID = "1.3.6.1.2.1.1.2.0"
SYS_DESCR_OID = "1.3.6.1.2.1.1.1.0"
MAX_DISCOVERED_INTERFACES = 5000
MAX_SYSTEM_DESCRIPTION_LENGTH = 4096
MAX_DATABASE_INTEGER = 2_147_483_647
MAX_SNMP_GAUGE32 = 4_294_967_295
_INTEGER_PATTERN = re.compile(r"^(?:0|[1-9][0-9]*)$")
_MAC_PATTERN = re.compile(r"^[0-9a-fA-F:.-]+$")


class DeviceDiscoveryError(ValueError):
    """A device response cannot be represented in inventory."""


@dataclass(frozen=True)
class DiscoveredInterface:
    if_index: int
    name: str
    description: str
    alias: str
    if_type: int | None
    speed_bps: int | None
    mac_address: str


@dataclass(frozen=True)
class DeviceDiscovery:
    sys_object_id: str
    system_description: str
    template_id: str
    vendor: str
    model: str
    device_type: str
    interfaces: tuple[DiscoveredInterface, ...]


async def discover_device(
    device: Device,
    *,
    templates: DeviceTemplateRegistry | None = None,
) -> DeviceDiscovery:
    registry = templates or load_default_device_templates()
    async with SNMPClient(device) as client:
        sys_object_id = (await client.get(SYS_OBJECT_ID_OID)).value
        sys_description = (await client.get(SYS_DESCR_OID)).value
        if (
            len(sys_description) > MAX_SYSTEM_DESCRIPTION_LENGTH
            or "\x00" in sys_description
        ):
            raise DeviceDiscoveryError("The system description exceeds the size limit.")

        template = registry.resolve(sys_object_id)
        interfaces = await _discover_interfaces(client, template)
        return DeviceDiscovery(
            sys_object_id=_normalize_device_oid(sys_object_id),
            system_description=sys_description,
            template_id=template.template_id,
            vendor=template.vendor,
            model=template.model,
            device_type=template.device_type,
            interfaces=interfaces,
        )


def persist_device_discovery(device: Device, result: DeviceDiscovery) -> Device:
    if device.pk is None:
        raise ValueError("A saved device is required to persist discovery results.")

    with transaction.atomic():
        current = Device.objects.select_for_update().get(pk=device.pk)
        current.sys_object_id = result.sys_object_id
        current.system_description = result.system_description
        current.discovery_template = result.template_id
        current.vendor = result.vendor
        current.model = result.model
        current.device_type = result.device_type
        current.save(
            update_fields=(
                "sys_object_id",
                "system_description",
                "discovery_template",
                "vendor",
                "model",
                "device_type",
                "updated_at",
            )
        )
        for discovered in result.interfaces:
            Interface.objects.update_or_create(
                device=current,
                if_index=discovered.if_index,
                defaults={
                    "name": discovered.name,
                    "description": discovered.description,
                    "alias": discovered.alias,
                    "if_type": discovered.if_type,
                    "speed_bps": discovered.speed_bps,
                    "mac_address": discovered.mac_address,
                },
            )
    return current


async def _discover_interfaces(
    client: SNMPClient,
    template: DeviceTemplate,
) -> tuple[DiscoveredInterface, ...]:
    interface_oids = template.interface_oids.as_mapping()
    columns: dict[str, dict[int, str]] = {}
    for column, oid in interface_oids.items():
        values = await client.walk(oid, max_rows=MAX_DISCOVERED_INTERFACES)
        columns[column] = _index_column(values, oid)

    indices = sorted({index for column in columns.values() for index in column})
    if len(indices) > MAX_DISCOVERED_INTERFACES:
        raise DeviceDiscoveryError("The device has too many interfaces to discover.")

    if_index_values = columns["index"]
    interfaces = []
    for if_index in indices:
        reported_index = if_index_values.get(if_index)
        if (
            reported_index is not None
            and _parse_integer(
                reported_index,
                "interface index",
                max_value=MAX_DATABASE_INTEGER,
            )
            != if_index
        ):
            raise DeviceDiscoveryError(
                "The device returned inconsistent interface indexes."
            )

        description = _bounded_text(columns["description"].get(if_index, ""), 255)
        name = _bounded_text(
            columns["name"].get(if_index) or description or f"if{if_index}",
            255,
        )
        alias = _bounded_text(columns["alias"].get(if_index, ""), 255)
        if_type = _optional_integer(
            columns["type"].get(if_index),
            "interface type",
            max_value=MAX_DATABASE_INTEGER,
        )
        high_speed = _optional_integer(
            columns["highSpeed"].get(if_index),
            "interface high speed",
            max_value=MAX_SNMP_GAUGE32,
        )
        speed = _optional_integer(
            columns["speed"].get(if_index),
            "interface speed",
            max_value=MAX_SNMP_GAUGE32,
        )
        speed_bps = high_speed * 1_000_000 if high_speed else speed
        if speed_bps == 0:
            speed_bps = None
        mac_address = _normalize_mac(columns["physicalAddress"].get(if_index, ""))
        interfaces.append(
            DiscoveredInterface(
                if_index=if_index,
                name=name,
                description=description,
                alias=alias,
                if_type=if_type,
                speed_bps=speed_bps,
                mac_address=mac_address,
            )
        )
    return tuple(interfaces)


def _index_column(values: list[SNMPValue], column_oid: str) -> dict[int, str]:
    result: dict[int, str] = {}
    prefix = f"{column_oid}."
    for value in values:
        if not value.oid.startswith(prefix):
            raise DeviceDiscoveryError(
                "The device returned an OID outside the table column."
            )
        suffix = value.oid[len(prefix) :]
        if not _INTEGER_PATTERN.fullmatch(suffix):
            raise DeviceDiscoveryError(
                "The device returned an invalid interface index."
            )
        if_index = int(suffix)
        if if_index < 1 or if_index > MAX_DATABASE_INTEGER:
            raise DeviceDiscoveryError(
                "The device returned an invalid interface index."
            )
        if if_index in result:
            raise DeviceDiscoveryError(
                "The device returned a duplicate interface index."
            )
        result[if_index] = value.value
    return result


def _parse_integer(
    value: str,
    field: str,
    *,
    max_value: int = 2**63 - 1,
) -> int:
    if not _INTEGER_PATTERN.fullmatch(value):
        raise DeviceDiscoveryError(f"The device returned an invalid {field}.")
    parsed = int(value)
    if parsed > max_value:
        raise DeviceDiscoveryError(f"The device returned an invalid {field}.")
    return parsed


def _optional_integer(
    value: str | None,
    field: str,
    *,
    max_value: int = 2**63 - 1,
) -> int | None:
    if value is None or value == "":
        return None
    return _parse_integer(value, field, max_value=max_value)


def _bounded_text(value: str, max_length: int) -> str:
    if len(value) > max_length or "\x00" in value:
        raise DeviceDiscoveryError("The device returned an invalid interface label.")
    return value


def _normalize_mac(value: str) -> str:
    raw = value[2:] if value[:2].lower() == "0x" else value
    if not raw:
        return ""
    if not _MAC_PATTERN.fullmatch(raw):
        raise DeviceDiscoveryError("The device returned an invalid physical address.")
    compact = raw.replace(":", "").replace("-", "").replace(".", "")
    if not compact:
        raise DeviceDiscoveryError("The device returned an invalid physical address.")
    if len(compact) == 12:
        return ":".join(compact[index : index + 2].upper() for index in range(0, 12, 2))
    if len(compact) <= 16 and len(compact) % 2 == 0:
        return compact.upper()
    raise DeviceDiscoveryError("The physical address exceeds inventory storage limits.")


def _normalize_device_oid(value: str) -> str:
    normalized = value.strip().removeprefix(".")
    if (
        not normalized
        or len(normalized) > 255
        or not all(part.isdigit() for part in normalized.split("."))
    ):
        raise DeviceDiscoveryError("The device returned an invalid sysObjectID.")
    return normalized
