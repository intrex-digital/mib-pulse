"""Receive authenticated SNMP notifications from registered devices."""

import asyncio
import ipaddress
import json
import logging
import math
import re
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol

from apps.devices.models import Device, SNMPVersion
from pysnmp.carrier.asyncio.dgram import udp, udp6
from pysnmp.entity import config
from pysnmp.entity.engine import SnmpEngine
from pysnmp.entity.rfc3413.ntfrcv import NotificationReceiver
from pysnmp.error import PySnmpError
from pysnmp.proto import rfc1157, rfc1905
from pysnmp.proto.rfc1902 import OctetString
from redis.exceptions import RedisError

from collectors.poller import load_active_devices
from collectors.snmp_client import SNMPClient, SNMPError

LOGGER = logging.getLogger(__name__)

RAW_TRAP_STREAM = "mibpulse:traps:raw"
TRAP_OID = "1.3.6.1.6.3.1.1.4.1.0"
MAX_TRAP_VARBINDS = 128
MAX_TRAP_OID_LENGTH = 256
MAX_TRAP_VALUE_LENGTH = 1024
MAX_TRAP_PAYLOAD_BYTES = 16 * 1024
MAX_PENDING_TRAPS = 1000
MAX_CONCURRENT_ENGINE_ID_QUERIES = 20
DEVICE_ENGINE_ID_RETRY_SECONDS = 300
DEFAULT_TRAP_RATE_PER_MINUTE = 60
DEFAULT_TRAP_BURST = 20
DEFAULT_DEVICE_REFRESH_SECONDS = 30
SNMP_ENGINE_ID_OID = "1.3.6.1.6.3.10.2.1.1.0"
_OID_PATTERN = re.compile(r"^(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*))*$")
_SNMP_VERSION_BY_SECURITY_MODEL = {1: "v1", 2: "v2c", 3: "v3"}
_NOTIFICATION_PDU_TAGS = {
    rfc1157.TrapPDU.tagSet,
    rfc1905.SNMPv2TrapPDU.tagSet,
    rfc1905.InformRequestPDU.tagSet,
}


class TrapStreamClient(Protocol):
    async def xadd(self, name: str, fields: Mapping[str, str]) -> str | bytes: ...


class TrapDeviceLoader(Protocol):
    async def __call__(self) -> list[Device]: ...


class TrapEngineIdLoader(Protocol):
    async def __call__(self, device: Device) -> bytes: ...


@dataclass(frozen=True)
class TrapNotification:
    device_id: int
    source_address: str
    snmp_version: str
    trap_oid: str
    received_at: datetime
    varbinds: tuple[tuple[str, str], ...]

    def as_stream_fields(self) -> dict[str, str]:
        if self.snmp_version not in {"v1", "v2c", "v3"}:
            raise ValueError("Unsupported SNMP notification version.")
        if not 1 <= self.device_id <= (1 << 63) - 1:
            raise ValueError("A valid device ID is required.")
        source = str(ipaddress.ip_address(self.source_address))
        if not _OID_PATTERN.fullmatch(self.trap_oid):
            raise ValueError("A numeric trap OID is required.")
        if self.received_at.tzinfo is None or self.received_at.utcoffset() is None:
            raise ValueError("Trap timestamps must be timezone-aware.")
        varbinds = json.dumps(
            [{"oid": oid, "value": value} for oid, value in self.varbinds],
            ensure_ascii=True,
            separators=(",", ":"),
        )
        if len(varbinds.encode("utf-8")) > MAX_TRAP_PAYLOAD_BYTES:
            raise ValueError("The SNMP notification exceeds its size limit.")
        return {
            "schema_version": "1",
            "device_id": str(self.device_id),
            "source_address": source,
            "snmp_version": self.snmp_version,
            "trap_oid": self.trap_oid,
            "received_at": self.received_at.astimezone(timezone.utc)
            .isoformat(timespec="microseconds")
            .replace("+00:00", "Z"),
            "varbinds": varbinds,
        }


class TrapStreamWriter:
    """Publishes accepted notifications to the non-evicting Redis stream."""

    def __init__(self, client: TrapStreamClient) -> None:
        self._client = client

    async def write(self, notification: TrapNotification) -> str:
        entry_id = await self._client.xadd(
            RAW_TRAP_STREAM,
            notification.as_stream_fields(),
        )
        return entry_id.decode("ascii") if isinstance(entry_id, bytes) else entry_id


class TrapRateLimiter:
    """Bounded per-device token bucket for authenticated notifications."""

    def __init__(
        self,
        *,
        rate_per_minute: int = DEFAULT_TRAP_RATE_PER_MINUTE,
        burst: int = DEFAULT_TRAP_BURST,
    ) -> None:
        if rate_per_minute < 1 or burst < 1:
            raise ValueError("Trap rate and burst limits must be positive.")
        self._rate_per_second = rate_per_minute / 60
        self._burst = float(burst)
        self._tokens: dict[int, tuple[float, float]] = {}

    def allow(self, device_id: int, *, now: float | None = None) -> bool:
        current = time.monotonic() if now is None else now
        tokens, updated_at = self._tokens.get(device_id, (self._burst, current))
        tokens = min(
            self._burst, tokens + max(0, current - updated_at) * self._rate_per_second
        )
        if tokens < 1:
            self._tokens[device_id] = (tokens, current)
            return False
        self._tokens[device_id] = (tokens - 1, current)
        return True


class TrapReceiver:
    """Async UDP receiver with credential, source, and queue bounds."""

    def __init__(
        self,
        writer: TrapStreamWriter,
        *,
        listen_address: str = "0.0.0.0",
        listen_port: int = 1162,
        device_loader: TrapDeviceLoader = load_active_devices,
        engine_id_loader: TrapEngineIdLoader | None = None,
        refresh_interval_seconds: float = DEFAULT_DEVICE_REFRESH_SECONDS,
        max_pending: int = MAX_PENDING_TRAPS,
    ) -> None:
        address = ipaddress.ip_address(listen_address)
        if not 0 <= listen_port <= 65535:
            raise ValueError("Trap listen port must be between 0 and 65535.")
        if not math.isfinite(refresh_interval_seconds) or refresh_interval_seconds <= 0:
            raise ValueError(
                "Device refresh interval must be a positive finite number."
            )
        if max_pending < 1:
            raise ValueError("Pending notification limit must be positive.")

        self.listen_address = str(address)
        self.listen_port = listen_port
        self._transport_domain = (
            udp6.DOMAIN_NAME if address.version == 6 else udp.DOMAIN_NAME
        )
        self._transport_class = (
            udp6.Udp6Transport if address.version == 6 else udp.UdpTransport
        )
        self._writer = writer
        self._device_loader = device_loader
        self._engine_id_loader = engine_id_loader or _load_device_engine_id
        self._refresh_interval = refresh_interval_seconds
        self._engine: SnmpEngine | None = None
        self._notification_receiver: NotificationReceiver | None = None
        self._transport = None
        self._queue: asyncio.Queue[TrapNotification] = asyncio.Queue(
            maxsize=max_pending
        )
        self._devices_by_id: dict[int, Device] = {}
        self._device_ids_by_address: dict[str, set[int]] = {}
        self._security_by_transport: dict[tuple[str, int], tuple[str, int]] = {}
        self._configured_communities: dict[str, str] = {}
        self._configured_v3_users: dict[tuple[str, bytes], tuple[object, ...]] = {}
        self._device_engine_ids: dict[int, tuple[tuple[object, ...], bytes]] = {}
        self._device_engine_id_retry_at: dict[
            int, tuple[tuple[object, ...], float]
        ] = {}
        self._rate_limiter = TrapRateLimiter()
        self._last_rate_warning: dict[int, float] = {}

    async def run(self, stop_event: asyncio.Event) -> None:
        engine = SnmpEngine()
        self._engine = engine
        queue_task = None
        refresh_task = None
        stop_task = None
        try:
            await self._refresh_devices()
            self._transport = self._transport_class().open_server_mode(
                (self.listen_address, self.listen_port)
            )
            config.add_transport(engine, self._transport_domain, self._transport)
            self._notification_receiver = NotificationReceiver(
                engine,
                self._receive_notification,
            )
            engine.observer.register_observer(
                self._capture_security_context,
                "rfc3412.prepareDataElements:unconfirmed",
                "rfc3412.prepareDataElements:confirmed",
                "rfc2576.prepareDataElements:unconfirmed",
                "rfc2576.prepareDataElements:confirmed",
            )

            queue_task = asyncio.create_task(self._write_notifications())
            refresh_task = asyncio.create_task(self._refresh_loop(stop_event))
            stop_task = asyncio.create_task(stop_event.wait())
            await asyncio.sleep(0)
            address = self.bound_address
            LOGGER.info(
                "SNMP trap receiver started",
                extra={
                    "listen_address": address[0] if address else self.listen_address,
                    "listen_port": address[1] if address else self.listen_port,
                    "device_count": len(self._devices_by_id),
                },
            )
            done, _ = await asyncio.wait(
                (queue_task, refresh_task, stop_task),
                return_when=asyncio.FIRST_COMPLETED,
            )
            if queue_task in done:
                await queue_task
            if refresh_task in done:
                await refresh_task
        finally:
            if stop_task is not None:
                stop_task.cancel()
            if refresh_task is not None:
                refresh_task.cancel()
            if self._notification_receiver is not None:
                self._notification_receiver.close(engine)
                self._notification_receiver = None
            engine.close_dispatcher()
            if queue_task is not None:
                try:
                    await asyncio.wait_for(self._queue.join(), timeout=5)
                except TimeoutError:
                    LOGGER.error(
                        "Pending SNMP notifications were not persisted during shutdown",
                        extra={"pending_count": self._queue.qsize()},
                    )
                if not queue_task.done():
                    queue_task.cancel()
            await asyncio.gather(
                *(
                    task
                    for task in (stop_task, refresh_task, queue_task)
                    if task is not None
                ),
                return_exceptions=True,
            )
            self._engine = None
            self._transport = None

    @property
    def bound_address(self) -> tuple[str, int] | None:
        transport = getattr(self._transport, "transport", None)
        if transport is None:
            return None
        address = transport.get_extra_info("sockname")
        return (address[0], address[1]) if address else None

    async def _refresh_loop(self, stop_event: asyncio.Event) -> None:
        while not stop_event.is_set():
            try:
                await asyncio.wait_for(
                    stop_event.wait(),
                    timeout=self._refresh_interval,
                )
                return
            except TimeoutError:
                await self._refresh_devices()

    async def _refresh_devices(self) -> None:
        devices = await self._device_loader()
        engine = self._engine
        if engine is None:
            self._devices_by_id = {device.pk: device for device in devices}
            self._device_ids_by_address = _index_devices_by_address(devices)
            return

        desired_communities: dict[str, str] = {}
        v3_users_by_name: dict[str, tuple[object, ...]] = {}
        v3_credentials_by_device: dict[int, tuple[str, tuple[object, ...]]] = {}
        valid_devices: dict[int, Device] = {}

        for device in devices:
            try:
                if device.snmp_version == SNMPVersion.V2C:
                    community = device.snmp_community
                    if not community:
                        raise SNMPError(
                            "SNMPv2c requires a configured community string."
                        )
                    desired_communities[str(device.pk)] = community
                    valid_devices[device.pk] = device
                    continue

                auth_data = SNMPClient._build_auth_data(device)
                if auth_data.userName in v3_users_by_name:
                    fingerprint = _v3_fingerprint(auth_data)
                    if v3_users_by_name[auth_data.userName] != fingerprint:
                        LOGGER.error(
                            "Conflicting SNMPv3 credentials use the same username",
                            extra={"device_id": device.pk},
                        )
                        continue
                else:
                    fingerprint = _v3_fingerprint(auth_data)
                    v3_users_by_name[auth_data.userName] = fingerprint
                v3_credentials_by_device[device.pk] = (auth_data.userName, fingerprint)
                valid_devices[device.pk] = device
            except SNMPError as error:
                LOGGER.warning(
                    "Device has invalid trap receiver credentials",
                    extra={"device_id": device.pk, "reason": str(error)},
                )

        device_engine_ids = await self._load_device_engine_ids(
            valid_devices,
            v3_credentials_by_device,
        )
        self._device_engine_id_retry_at = {
            device_id: retry
            for device_id, retry in self._device_engine_id_retry_at.items()
            if device_id in v3_credentials_by_device
        }
        desired_v3_users: dict[tuple[str, bytes], tuple[object, ...]] = {}
        local_engine_id = engine.snmpEngineID.asOctets()
        for device_id, (username, fingerprint) in v3_credentials_by_device.items():
            desired_v3_users[(username, local_engine_id)] = fingerprint
            remote_engine_id = device_engine_ids.get(device_id)
            if remote_engine_id is not None:
                desired_v3_users[(username, remote_engine_id)] = fingerprint

        for community_index in (
            self._configured_communities.keys() - desired_communities.keys()
        ):
            config.delete_v1_system(engine, community_index)
        for community_index, community in desired_communities.items():
            if self._configured_communities.get(community_index) != community:
                if community_index in self._configured_communities:
                    config.delete_v1_system(engine, community_index)
                config.add_v1_system(
                    engine,
                    community_index,
                    community,
                    securityName=community_index,
                )

        for username, engine_id in (
            self._configured_v3_users.keys() - desired_v3_users.keys()
        ):
            config.delete_v3_user(
                engine,
                username,
                securityEngineId=OctetString(engine_id),
            )
        for (username, engine_id), fingerprint in desired_v3_users.items():
            if self._configured_v3_users.get((username, engine_id)) != fingerprint:
                if (username, engine_id) in self._configured_v3_users:
                    config.delete_v3_user(
                        engine,
                        username,
                        securityEngineId=OctetString(engine_id),
                    )
                _register_v3_user(engine, username, fingerprint, engine_id)

        self._configured_communities = desired_communities
        self._configured_v3_users = desired_v3_users
        self._device_engine_ids = {
            device_id: (
                self._engine_id_cache_key(valid_devices[device_id], fingerprint),
                engine_id,
            )
            for device_id, (_, fingerprint) in v3_credentials_by_device.items()
            if (engine_id := device_engine_ids.get(device_id)) is not None
        }
        self._devices_by_id = valid_devices
        self._device_ids_by_address = _index_devices_by_address(valid_devices.values())
        self._security_by_transport.clear()
        LOGGER.info(
            "Refreshed SNMP trap receiver device credentials",
            extra={"device_count": len(valid_devices)},
        )

    async def _load_device_engine_ids(
        self,
        devices: dict[int, Device],
        credentials: dict[int, tuple[str, tuple[object, ...]]],
    ) -> dict[int, bytes]:
        engine_ids: dict[int, bytes] = {}
        pending: list[tuple[int, Device]] = []
        now = time.monotonic()
        for device_id, (_username, fingerprint) in credentials.items():
            device = devices[device_id]
            cache_key = self._engine_id_cache_key(device, fingerprint)
            cached = self._device_engine_ids.get(device_id)
            if cached is not None and cached[0] == cache_key:
                engine_ids[device_id] = cached[1]
            else:
                retry = self._device_engine_id_retry_at.get(device_id)
                if retry is not None and retry[0] == cache_key and retry[1] > now:
                    continue
                pending.append((device_id, device))

        semaphore = asyncio.Semaphore(MAX_CONCURRENT_ENGINE_ID_QUERIES)

        async def load(device_id: int, device: Device) -> tuple[int, bytes | None]:
            try:
                async with semaphore:
                    engine_id = await self._engine_id_loader(device)
                if not 5 <= len(engine_id) <= 32:
                    raise SNMPError("The device returned an invalid SNMP engine ID.")
                self._device_engine_id_retry_at.pop(device_id, None)
                return device_id, engine_id
            except SNMPError as error:
                self._device_engine_id_retry_at[device_id] = (
                    self._engine_id_cache_key(
                        device,
                        credentials[device_id][1],
                    ),
                    time.monotonic() + DEVICE_ENGINE_ID_RETRY_SECONDS,
                )
                LOGGER.warning(
                    "Could not load the SNMPv3 device engine ID",
                    extra={"device_id": device_id, "reason": str(error)},
                )
                return device_id, None

        results = await asyncio.gather(
            *(load(device_id, device) for device_id, device in pending)
        )
        engine_ids.update(
            (device_id, engine_id)
            for device_id, engine_id in results
            if engine_id is not None
        )
        return engine_ids

    @staticmethod
    def _engine_id_cache_key(
        device: Device,
        credential_fingerprint: tuple[object, ...],
    ) -> tuple[object, ...]:
        return (
            *credential_fingerprint,
            str(device.management_address),
            device.snmp_port,
        )

    def _capture_security_context(
        self,
        _engine: SnmpEngine,
        _execution_point: str,
        variables: Mapping[str, object],
        _context: object,
    ) -> None:
        pdu = variables.get("pdu")
        if getattr(pdu, "tagSet", None) not in _NOTIFICATION_PDU_TAGS:
            return
        address = variables.get("transportAddress")
        security_name = variables.get("securityName")
        security_model = variables.get("securityModel")
        if address is None or security_name is None or security_model is None:
            return
        source_key = _transport_key(address)
        if source_key is None:
            return
        principal = _pretty(security_name)
        try:
            model = int(security_model)
        except (TypeError, ValueError):
            return
        self._security_by_transport[source_key] = (principal, model)

    def _receive_notification(
        self,
        engine: SnmpEngine,
        state_reference: int,
        _context_engine_id: object,
        _context_name: object,
        varbinds: tuple,
        _context: object = None,
    ) -> None:
        try:
            _transport_domain, address = engine.message_dispatcher.get_transport_info(
                state_reference
            )
        except PySnmpError:
            LOGGER.warning("Could not determine SNMP notification source")
            return
        source_key = _transport_key(address)
        if source_key is None:
            LOGGER.warning("Rejected SNMP notification with an invalid source address")
            return
        security = self._security_by_transport.pop(source_key, None)
        if security is None:
            LOGGER.debug(
                "Rejected SNMP notification without an authenticated security context",
                extra={"source_address": source_key[0]},
            )
            return
        principal, security_model = security
        device_id = self._resolve_device_id(source_key[0], principal, security_model)
        if device_id is None:
            LOGGER.debug(
                "Rejected SNMP notification from an unknown device or principal",
                extra={"source_address": source_key[0]},
            )
            return
        if not self._rate_limiter.allow(device_id):
            now = time.monotonic()
            last_warning = self._last_rate_warning.get(device_id, 0)
            if now - last_warning >= 60:
                LOGGER.warning(
                    "Rate-limited SNMP notifications from device",
                    extra={"device_id": device_id, "source_address": source_key[0]},
                )
                self._last_rate_warning[device_id] = now
            return
        try:
            notification = _build_notification(
                device_id=device_id,
                source_address=source_key[0],
                security_model=security_model,
                varbinds=varbinds,
            )
        except ValueError as error:
            LOGGER.warning(
                "Rejected malformed SNMP notification",
                extra={"device_id": device_id, "reason": str(error)},
            )
            return
        try:
            self._queue.put_nowait(notification)
        except asyncio.QueueFull:
            LOGGER.error(
                "SNMP notification queue is full; notification was dropped",
                extra={"device_id": device_id, "trap_oid": notification.trap_oid},
            )

    def _resolve_device_id(
        self,
        source_address: str,
        principal: str,
        security_model: int,
    ) -> int | None:
        if security_model == 3:
            candidate_ids = self._device_ids_by_address.get(source_address, set())
            candidates = [
                device_id
                for device_id in candidate_ids
                if self._devices_by_id[device_id].snmp_version == SNMPVersion.V3
                and self._devices_by_id[device_id].snmp_username == principal
            ]
            return candidates[0] if len(candidates) == 1 else None
        if security_model in {1, 2}:
            try:
                device_id = int(principal)
            except ValueError:
                return None
            device = self._devices_by_id.get(device_id)
            if (
                device is None
                or device.snmp_version != SNMPVersion.V2C
                or str(device.management_address) != source_address
            ):
                return None
            return device_id
        return None

    async def _write_notifications(self) -> None:
        while True:
            notification = await self._queue.get()
            try:
                entry_id = await self._writer.write(notification)
            except RedisError:
                LOGGER.exception(
                    "Could not persist SNMP notification to the durable stream",
                    extra={"device_id": notification.device_id},
                )
                raise
            finally:
                self._queue.task_done()
            LOGGER.info(
                "Persisted SNMP notification",
                extra={
                    "device_id": notification.device_id,
                    "trap_oid": notification.trap_oid,
                    "stream_entry_id": entry_id,
                },
            )


def _index_devices_by_address(devices) -> dict[str, set[int]]:
    indexed: dict[str, set[int]] = {}
    for device in devices:
        address = str(ipaddress.ip_address(str(device.management_address)))
        indexed.setdefault(address, set()).add(device.pk)
    return indexed


def _transport_key(address: object) -> tuple[str, int] | None:
    if not isinstance(address, (tuple, list)) or len(address) < 2:
        return None
    try:
        host = str(ipaddress.ip_address(str(address[0])))
        port = int(address[1])
    except (TypeError, ValueError):
        return None
    if not 1 <= port <= 65535:
        return None
    return host, port


def _pretty(value: object) -> str:
    pretty_print = getattr(value, "prettyPrint", None)
    return str(pretty_print()) if callable(pretty_print) else str(value)


def _v3_fingerprint(auth_data: object) -> tuple[object, ...]:
    return (
        auth_data.userName,
        auth_data.authentication_key,
        auth_data.authentication_protocol,
        auth_data.privacy_key,
        auth_data.privacy_protocol,
    )


async def _load_device_engine_id(device: Device) -> bytes:
    async with SNMPClient(device, timeout=2, retries=0) as client:
        result = await client.get(SNMP_ENGINE_ID_OID)
    rendered = result.value
    if not rendered.startswith("0x"):
        raise SNMPError("The device returned an invalid SNMP engine ID.")
    try:
        engine_id = bytes.fromhex(rendered[2:])
    except ValueError as error:
        raise SNMPError("The device returned an invalid SNMP engine ID.") from error
    if not 5 <= len(engine_id) <= 32:
        raise SNMPError("The device returned an invalid SNMP engine ID.")
    return engine_id


def _register_v3_user(
    engine: SnmpEngine,
    username: str,
    fingerprint: tuple[object, ...],
    engine_id: bytes,
) -> None:
    _, auth_key, auth_protocol, privacy_key, privacy_protocol = fingerprint
    config.add_v3_user(
        engine,
        username,
        authProtocol=auth_protocol,
        authKey=auth_key,
        privProtocol=privacy_protocol,
        privKey=privacy_key,
        securityEngineId=OctetString(engine_id),
    )


def _build_notification(
    *,
    device_id: int,
    source_address: str,
    security_model: int,
    varbinds: tuple,
) -> TrapNotification:
    if security_model not in _SNMP_VERSION_BY_SECURITY_MODEL:
        raise ValueError("Unsupported SNMP security model.")
    if not 1 <= len(varbinds) <= MAX_TRAP_VARBINDS:
        raise ValueError("The SNMP notification has an invalid varbind count.")

    bounded = []
    trap_oid = None
    for oid_value, value in varbinds:
        oid = _pretty(oid_value).lstrip(".")
        rendered_value = _pretty(value)
        if (
            len(oid) > MAX_TRAP_OID_LENGTH
            or _OID_PATTERN.fullmatch(oid) is None
            or len(rendered_value) > MAX_TRAP_VALUE_LENGTH
        ):
            raise ValueError("The SNMP notification contains an invalid varbind.")
        bounded.append((oid, rendered_value))
        if oid == TRAP_OID:
            trap_oid = rendered_value.lstrip(".")
    if trap_oid is None or len(trap_oid) > MAX_TRAP_OID_LENGTH:
        raise ValueError("The SNMP notification is missing its trap OID.")
    if _OID_PATTERN.fullmatch(trap_oid) is None:
        raise ValueError("The SNMP notification contains an invalid trap OID.")

    notification = TrapNotification(
        device_id=device_id,
        source_address=source_address,
        snmp_version=_SNMP_VERSION_BY_SECURITY_MODEL[security_model],
        trap_oid=trap_oid,
        received_at=datetime.now(timezone.utc),
        varbinds=tuple(bounded),
    )
    notification.as_stream_fields()
    return notification
