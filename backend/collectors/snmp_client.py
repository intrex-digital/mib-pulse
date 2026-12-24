"""Read-only SNMP collection helpers."""

import asyncio
import ipaddress
import re
from dataclasses import dataclass
from typing import AsyncIterator

from apps.devices.models import Device, SNMPVersion
from pysnmp.entity.engine import SnmpEngine
from pysnmp.error import PySnmpError
from pysnmp.hlapi.v3arch.asyncio import (
    CommunityData,
    ContextData,
    ObjectIdentity,
    ObjectType,
    Udp6TransportTarget,
    UdpTransportTarget,
    UsmUserData,
    get_cmd,
    usm3DESEDEPrivProtocol,
    usmAesCfb128Protocol,
    usmAesCfb192Protocol,
    usmAesCfb256Protocol,
    usmDESPrivProtocol,
    usmHMAC128SHA224AuthProtocol,
    usmHMAC192SHA256AuthProtocol,
    usmHMAC256SHA384AuthProtocol,
    usmHMAC384SHA512AuthProtocol,
    usmHMACMD5AuthProtocol,
    usmHMACSHAAuthProtocol,
    usmNoAuthProtocol,
    usmNoPrivProtocol,
    walk_cmd,
)
from pysnmp.proto.errind import RequestTimedOut
from pysnmp.proto.rfc1905 import NoSuchInstance, NoSuchObject

DEFAULT_TIMEOUT_SECONDS = 2.0
MAX_TIMEOUT_SECONDS = 10.0
DEFAULT_RETRIES = 1
MAX_RETRIES = 3
DEFAULT_WALK_ROWS = 1000
MAX_WALK_ROWS = 10_000
MAX_WALK_RESPONSE_BYTES = 4 * 1024 * 1024
_OID_PATTERN = re.compile(r"^\.?(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*))*$")

_AUTH_PROTOCOLS = {
    "md5": usmHMACMD5AuthProtocol,
    "sha": usmHMACSHAAuthProtocol,
    "sha1": usmHMACSHAAuthProtocol,
    "sha224": usmHMAC128SHA224AuthProtocol,
    "sha256": usmHMAC192SHA256AuthProtocol,
    "sha384": usmHMAC256SHA384AuthProtocol,
    "sha512": usmHMAC384SHA512AuthProtocol,
}
_PRIVACY_PROTOCOLS = {
    "3des": usm3DESEDEPrivProtocol,
    "aes128": usmAesCfb128Protocol,
    "aes192": usmAesCfb192Protocol,
    "aes256": usmAesCfb256Protocol,
    "des": usmDESPrivProtocol,
}


class SNMPError(Exception):
    """Base error for a sanitized SNMP client failure."""


class SNMPConfigurationError(SNMPError):
    """The saved device settings cannot be used for an SNMP request."""


class SNMPTimeoutError(SNMPError):
    """The device did not respond within the configured retry window."""


class SNMPRequestError(SNMPError):
    """The device or transport rejected an SNMP request."""


class SNMPWalkLimitError(SNMPError):
    """An SNMP walk exceeded its configured row limit."""


@dataclass(frozen=True)
class SNMPValue:
    oid: str
    value: str


class SNMPClient:
    """Read-only SNMP client for a saved device, with bounded request settings."""

    def __init__(
        self,
        device: Device,
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        retries: int = DEFAULT_RETRIES,
    ) -> None:
        if not device.is_active:
            raise SNMPConfigurationError("Inactive devices cannot be polled.")
        if not 0 < timeout <= MAX_TIMEOUT_SECONDS:
            raise SNMPConfigurationError(
                f"Timeout must be greater than 0 and no more than "
                f"{MAX_TIMEOUT_SECONDS:g} seconds."
            )
        if not 0 <= retries <= MAX_RETRIES:
            raise SNMPConfigurationError(
                f"Retries must be between 0 and {MAX_RETRIES}."
            )

        self._address = str(device.management_address)
        self._port = device.snmp_port
        self._timeout = timeout
        self._retries = retries
        self._engine: SnmpEngine | None = None
        self._auth_data = self._build_auth_data(device)

    async def __aenter__(self) -> "SNMPClient":
        self._get_engine()
        return self

    async def __aexit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        if self._engine is not None:
            self._engine.close_dispatcher()
            self._engine = None

    async def get(self, oid: str) -> SNMPValue:
        normalized_oid = _validate_oid(oid)
        try:
            indication, status, _, var_binds = await get_cmd(
                self._get_engine(),
                self._auth_data,
                await self._transport_target(),
                ContextData(),
                ObjectType(ObjectIdentity(normalized_oid)),
                lookupMib=False,
            )
        except (OSError, PySnmpError, asyncio.TimeoutError):
            raise SNMPRequestError("The SNMP request could not be completed.") from None

        _raise_for_response(indication, status)
        if not var_binds:
            raise SNMPRequestError("The SNMP agent returned an empty response.")

        name, value = var_binds[0]
        if isinstance(value, (NoSuchInstance, NoSuchObject)):
            raise SNMPRequestError("The requested OID is not available.")
        return SNMPValue(name.prettyPrint(), value.prettyPrint())

    async def walk(
        self,
        oid: str,
        *,
        max_rows: int = DEFAULT_WALK_ROWS,
    ) -> list[SNMPValue]:
        normalized_oid = _validate_oid(oid)
        if not 1 <= max_rows <= MAX_WALK_ROWS:
            raise SNMPConfigurationError(
                f"Walk row limit must be between 1 and {MAX_WALK_ROWS}."
            )

        values: list[SNMPValue] = []
        response_bytes = 0
        try:
            responses: AsyncIterator[tuple[object, object, object, tuple]] = walk_cmd(
                self._get_engine(),
                self._auth_data,
                await self._transport_target(),
                ContextData(),
                ObjectType(ObjectIdentity(normalized_oid)),
                lookupMib=False,
                lexicographicMode=False,
                maxRows=max_rows + 1,
            )
            async for indication, status, _, var_binds in responses:
                _raise_for_response(indication, status)
                for name, value in var_binds:
                    oid_text = name.prettyPrint()
                    value_text = value.prettyPrint()
                    response_bytes += len(oid_text.encode("utf-8")) + len(
                        value_text.encode("utf-8")
                    )
                    if response_bytes > MAX_WALK_RESPONSE_BYTES:
                        raise SNMPWalkLimitError(
                            "The SNMP walk exceeded its response-size limit."
                        )
                    values.append(SNMPValue(oid_text, value_text))
                    if len(values) > max_rows:
                        raise SNMPWalkLimitError(
                            "The SNMP walk exceeded its configured row limit."
                        )
        except (OSError, PySnmpError, asyncio.TimeoutError):
            raise SNMPRequestError("The SNMP walk could not be completed.") from None
        return values

    def _get_engine(self) -> SnmpEngine:
        if self._engine is None:
            self._engine = SnmpEngine()
        return self._engine

    async def _transport_target(self) -> UdpTransportTarget | Udp6TransportTarget:
        address = ipaddress.ip_address(self._address)
        target_type = (
            Udp6TransportTarget if address.version == 6 else UdpTransportTarget
        )
        return await target_type.create(
            (self._address, self._port),
            timeout=self._timeout,
            retries=self._retries,
        )

    @staticmethod
    def _build_auth_data(device: Device) -> CommunityData | UsmUserData:
        if device.snmp_version == SNMPVersion.V2C:
            community = device.snmp_community
            if not community:
                raise SNMPConfigurationError(
                    "SNMPv2c requires a configured community string."
                )
            return CommunityData(community, mpModel=1)

        if device.snmp_version != SNMPVersion.V3:
            raise SNMPConfigurationError("The configured SNMP version is unsupported.")

        username = device.snmp_username
        if not username:
            raise SNMPConfigurationError("SNMPv3 requires a configured username.")

        auth_key = device.snmp_auth_key
        privacy_key = device.snmp_privacy_key
        auth_protocol_name = _normalize_protocol(device.snmp_auth_protocol)
        privacy_protocol_name = _normalize_protocol(device.snmp_privacy_protocol)
        if auth_key and not auth_protocol_name:
            raise SNMPConfigurationError(
                "SNMPv3 authentication requires an authentication protocol."
            )
        if not auth_key and auth_protocol_name:
            raise SNMPConfigurationError(
                "SNMPv3 authentication protocol requires an authentication key."
            )
        if privacy_key and not auth_key:
            raise SNMPConfigurationError(
                "SNMPv3 privacy requires authentication to be configured."
            )
        if privacy_key and not privacy_protocol_name:
            raise SNMPConfigurationError("SNMPv3 privacy requires a privacy protocol.")
        if not privacy_key and privacy_protocol_name:
            raise SNMPConfigurationError(
                "SNMPv3 privacy protocol requires a privacy key."
            )

        if auth_key and len(auth_key.encode("utf-8")) < 8:
            raise SNMPConfigurationError(
                "SNMPv3 authentication keys must contain at least 8 bytes."
            )
        if privacy_key and len(privacy_key.encode("utf-8")) < 8:
            raise SNMPConfigurationError(
                "SNMPv3 privacy keys must contain at least 8 bytes."
            )

        auth_protocol = (
            _AUTH_PROTOCOLS.get(auth_protocol_name)
            if auth_protocol_name
            else usmNoAuthProtocol
        )
        privacy_protocol = (
            _PRIVACY_PROTOCOLS.get(privacy_protocol_name)
            if privacy_protocol_name
            else usmNoPrivProtocol
        )
        if auth_protocol is None:
            raise SNMPConfigurationError(
                "The configured SNMPv3 authentication protocol is unsupported."
            )
        if privacy_protocol is None:
            raise SNMPConfigurationError(
                "The configured SNMPv3 privacy protocol is unsupported."
            )
        return UsmUserData(
            username,
            authKey=auth_key or None,
            privKey=privacy_key or None,
            authProtocol=auth_protocol,
            privProtocol=privacy_protocol,
        )


def _normalize_protocol(protocol: str) -> str:
    return protocol.strip().lower().replace("-", "").replace("_", "")


def _validate_oid(oid: str) -> str:
    normalized_oid = oid.strip()
    if len(normalized_oid) > 256 or not _OID_PATTERN.fullmatch(normalized_oid):
        raise SNMPConfigurationError("A numeric object identifier is required.")
    return normalized_oid.lstrip(".")


def _raise_for_response(indication: object, status: object) -> None:
    if indication is not None:
        if isinstance(indication, RequestTimedOut):
            raise SNMPTimeoutError(
                "The SNMP request timed out; check device reachability and credentials."
            )
        raise SNMPRequestError(
            "The SNMP agent rejected or could not process the request."
        )
    if status:
        raise SNMPRequestError("The SNMP agent returned an error status.")
