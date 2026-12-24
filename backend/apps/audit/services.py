from django.contrib.auth.models import AbstractBaseUser

from apps.audit.models import AuditEvent

_SENSITIVE_DETAIL_PARTS = (
    "password",
    "secret",
    "token",
    "credential",
    "community",
    "authorization",
    "cookie",
)


def _validate_detail_keys(details: object) -> None:
    if isinstance(details, dict):
        for key, value in details.items():
            normalized_key = "".join(
                character for character in str(key).casefold() if character.isalnum()
            )
            if any(part in normalized_key for part in _SENSITIVE_DETAIL_PARTS):
                raise ValueError(
                    "Sensitive fields cannot be recorded in audit details."
                )
            _validate_detail_keys(value)
    elif isinstance(details, (list, tuple)):
        for value in details:
            _validate_detail_keys(value)


def record_event(
    *,
    action: str,
    actor: AbstractBaseUser | None = None,
    target_type: str = "",
    target_id: str | int = "",
    target_label: str = "",
    details: dict[str, object] | None = None,
) -> AuditEvent:
    if not action or len(action) > 100:
        raise ValueError("Audit event action must contain 1 to 100 characters.")

    event_details = details or {}
    _validate_detail_keys(event_details)
    authenticated_actor = actor is not None and actor.is_authenticated
    return AuditEvent.objects.create(
        actor_id=str(actor.pk) if authenticated_actor and actor.pk is not None else "",
        actor_username=actor.get_username() if authenticated_actor else "",
        action=action,
        target_type=target_type,
        target_id=str(target_id),
        target_label=target_label,
        details=event_details,
    )
