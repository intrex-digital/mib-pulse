import json
import re
from dataclasses import dataclass
from pathlib import Path

_SOURCE_PATH = Path(__file__).resolve()
_PROJECT_TEMPLATE_DIRECTORY = _SOURCE_PATH.parents[2] / "drivers" / "device_templates"
_BACKEND_TEMPLATE_DIRECTORY = _SOURCE_PATH.parents[1] / "drivers" / "device_templates"
DEFAULT_TEMPLATE_DIRECTORY = (
    _PROJECT_TEMPLATE_DIRECTORY
    if _PROJECT_TEMPLATE_DIRECTORY.is_dir()
    else _BACKEND_TEMPLATE_DIRECTORY
)
MAX_TEMPLATE_SIZE_BYTES = 64 * 1024
_OID_PATTERN = re.compile(r"^(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*))*$")
_SLUG_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_INTERFACE_OID_KEYS = {
    "index",
    "name",
    "description",
    "alias",
    "type",
    "speed",
    "highSpeed",
    "physicalAddress",
}


class DeviceTemplateError(ValueError):
    """A device template is missing, ambiguous, or invalid."""


@dataclass(frozen=True)
class InterfaceOids:
    index: str
    name: str
    description: str
    alias: str
    type: str
    speed: str
    high_speed: str
    physical_address: str

    def as_mapping(self) -> dict[str, str]:
        return {
            "index": self.index,
            "name": self.name,
            "description": self.description,
            "alias": self.alias,
            "type": self.type,
            "speed": self.speed,
            "highSpeed": self.high_speed,
            "physicalAddress": self.physical_address,
        }


@dataclass(frozen=True)
class DeviceTemplate:
    template_id: str
    sys_object_id_prefixes: tuple[str, ...]
    fallback: bool
    vendor: str
    model: str
    device_type: str
    interface_oids: InterfaceOids


class DeviceTemplateRegistry:
    def __init__(self, templates: tuple[DeviceTemplate, ...]) -> None:
        if not templates:
            raise DeviceTemplateError("At least one device template is required.")

        fallback_templates = [template for template in templates if template.fallback]
        if len(fallback_templates) != 1:
            raise DeviceTemplateError(
                "Exactly one fallback device template is required."
            )

        template_ids: set[str] = set()
        prefixes: set[str] = set()
        for template in templates:
            if template.template_id in template_ids:
                raise DeviceTemplateError("Device template IDs must be unique.")
            template_ids.add(template.template_id)
            for prefix in template.sys_object_id_prefixes:
                if prefix in prefixes:
                    raise DeviceTemplateError(
                        "sysObjectID prefixes must not be duplicated."
                    )
                prefixes.add(prefix)
            if template.fallback and template.sys_object_id_prefixes:
                raise DeviceTemplateError(
                    "The fallback template cannot declare sysObjectID prefixes."
                )
            if not template.fallback and not template.sys_object_id_prefixes:
                raise DeviceTemplateError(
                    "A matched template must declare a sysObjectID prefix."
                )

        self._templates = templates
        self._fallback = fallback_templates[0]

    @classmethod
    def from_directory(cls, directory: Path) -> "DeviceTemplateRegistry":
        template_directory = directory.resolve()
        if not template_directory.is_dir():
            raise DeviceTemplateError("The device template directory is unavailable.")

        template_files = sorted(template_directory.glob("*.json"))
        if not template_files:
            raise DeviceTemplateError("No JSON device templates were found.")

        templates = []
        for template_file in template_files:
            if (
                template_file.is_symlink()
                or not template_file.is_file()
                or template_file.resolve().parent != template_directory
            ):
                raise DeviceTemplateError("Device templates must be regular files.")
            try:
                if template_file.stat().st_size > MAX_TEMPLATE_SIZE_BYTES:
                    raise DeviceTemplateError(
                        "A device template exceeds the size limit."
                    )
                payload = json.loads(template_file.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
                raise DeviceTemplateError(
                    f"Could not read device template {template_file.name}."
                ) from error
            templates.append(_parse_template(payload, template_file.name))
        return cls(tuple(templates))

    def resolve(self, sys_object_id: str) -> DeviceTemplate:
        normalized_id = _normalize_oid(sys_object_id)
        matches = [
            (prefix, template)
            for template in self._templates
            for prefix in template.sys_object_id_prefixes
            if normalized_id == prefix or normalized_id.startswith(f"{prefix}.")
        ]
        if not matches:
            return self._fallback
        return max(matches, key=lambda match: len(match[0]))[1]


def load_default_device_templates() -> DeviceTemplateRegistry:
    return DeviceTemplateRegistry.from_directory(DEFAULT_TEMPLATE_DIRECTORY)


def _parse_template(payload: object, filename: str) -> DeviceTemplate:
    if not isinstance(payload, dict):
        raise DeviceTemplateError(f"Device template {filename} must be a JSON object.")

    expected_keys = {
        "id",
        "sysObjectIdPrefixes",
        "fallback",
        "vendor",
        "model",
        "deviceType",
        "interfaceOids",
    }
    if set(payload) != expected_keys:
        raise DeviceTemplateError(
            f"Device template {filename} has an invalid field set."
        )

    template_id = _required_string(payload["id"], "id", filename, max_length=64)
    if not _SLUG_PATTERN.fullmatch(template_id):
        raise DeviceTemplateError(f"Device template {filename} has an invalid ID.")

    raw_prefixes = payload["sysObjectIdPrefixes"]
    if not isinstance(raw_prefixes, list) or not all(
        isinstance(prefix, str) for prefix in raw_prefixes
    ):
        raise DeviceTemplateError(
            f"Device template {filename} has invalid sysObjectID prefixes."
        )
    prefixes = tuple(_normalize_oid(prefix) for prefix in raw_prefixes)

    fallback = payload["fallback"]
    if not isinstance(fallback, bool):
        raise DeviceTemplateError(
            f"Device template {filename} must declare a boolean fallback flag."
        )

    vendor = _required_string(payload["vendor"], "vendor", filename, max_length=120)
    model = _required_string(payload["model"], "model", filename, max_length=120)
    device_type = _required_string(
        payload["deviceType"], "deviceType", filename, max_length=32
    )
    if not _SLUG_PATTERN.fullmatch(device_type):
        raise DeviceTemplateError(
            f"Device template {filename} has an invalid device type."
        )

    interface_oids = payload["interfaceOids"]
    if not isinstance(interface_oids, dict) or set(interface_oids) != (
        _INTERFACE_OID_KEYS
    ):
        raise DeviceTemplateError(
            f"Device template {filename} has invalid interface OIDs."
        )
    normalized_oids = {
        key: _normalize_oid(value)
        for key, value in interface_oids.items()
        if isinstance(value, str)
    }
    if set(normalized_oids) != _INTERFACE_OID_KEYS:
        raise DeviceTemplateError(
            f"Device template {filename} has invalid interface OIDs."
        )
    if len(set(normalized_oids.values())) != len(normalized_oids):
        raise DeviceTemplateError(
            f"Device template {filename} reuses an interface OID."
        )

    return DeviceTemplate(
        template_id=template_id,
        sys_object_id_prefixes=prefixes,
        fallback=fallback,
        vendor=vendor,
        model=model,
        device_type=device_type,
        interface_oids=InterfaceOids(
            index=normalized_oids["index"],
            name=normalized_oids["name"],
            description=normalized_oids["description"],
            alias=normalized_oids["alias"],
            type=normalized_oids["type"],
            speed=normalized_oids["speed"],
            high_speed=normalized_oids["highSpeed"],
            physical_address=normalized_oids["physicalAddress"],
        ),
    )


def _required_string(
    value: object,
    field: str,
    filename: str,
    *,
    max_length: int,
) -> str:
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > max_length
        or "\x00" in value
    ):
        raise DeviceTemplateError(f"Device template {filename} has an invalid {field}.")
    return value.strip()


def _normalize_oid(value: str) -> str:
    normalized = value.strip().removeprefix(".")
    if len(normalized) > 255 or not _OID_PATTERN.fullmatch(normalized):
        raise DeviceTemplateError("A template OID must be a numeric object identifier.")
    arcs = [int(arc) for arc in normalized.split(".")]
    if len(arcs) < 2 or arcs[0] > 2 or (arcs[0] < 2 and arcs[1] > 39):
        raise DeviceTemplateError("A template OID has an invalid root.")
    return normalized
