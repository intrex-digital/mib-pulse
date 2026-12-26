import pytest
from apps.accounts.models import Site, User, UserRole
from apps.alerts.delivery_policy import MAX_ATTEMPTS
from apps.alerts.models import (
    AlertSeverity,
    AlertState,
    AlertTelegramDelivery,
    AlertTelegramEvent,
    AlertTelegramStatus,
)
from apps.alerts.services import create_alert, transition_alert
from apps.alerts.telegram_delivery import process_telegram_deliveries
from apps.devices.models import Device, Interface
from django.test import Client, override_settings
from django.urls import reverse
from django.utils import timezone
from integrations.telegram import TelegramTransportError

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _fast_password_hasher():
    with override_settings(
        PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"]
    ):
        yield


def _user(
    username: str,
    role: UserRole,
    *,
    sites: tuple[Site, ...] = (),
    chat_id: int | None = None,
) -> User:
    user = User.objects.create_user(
        username=username,
        password="Strong-unique-password-512!",
        role=role,
    )
    user.sites.add(*sites)
    if chat_id is not None:
        user.telegram_chat_id = str(chat_id)
        user.telegram_linked_at = timezone.now()
        user.save(update_fields=("telegram_chat_id", "telegram_linked_at"))
    return user


def _alert(
    site: Site, *, device: Device | None = None, interface: Interface | None = None
):
    alert, created = create_alert(
        deduplication_key=f"telegram:{site.pk}",
        title="<Uplink> down",
        message="Port <eth0> is down & not responding.",
        severity=AlertSeverity.CRITICAL,
        site=site,
        device=device,
        interface=interface,
    )
    assert created
    return alert


def test_alerts_are_sent_only_to_linked_site_viewers_and_status_is_private(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    site = Site.objects.create(name="North <site>")
    other_site = Site.objects.create(name="South")
    device = Device.objects.create(
        site=site,
        name="Core <router>",
        management_address="192.0.2.10",
    )
    interface = Interface.objects.create(device=device, if_index=1, name="uplink0")
    noc = _user("north-noc", UserRole.NOC_LEAD, sites=(site,), chat_id=248_012_345)
    _user("north-fiber", UserRole.FIBER_TECH, sites=(site,), chat_id=248_012_346)
    _user("global-admin", UserRole.SUPER_ADMIN, chat_id=248_012_347)
    _user("south-noc", UserRole.NOC_LEAD, sites=(other_site,), chat_id=248_012_348)
    _user("unlinked-noc", UserRole.NOC_LEAD, sites=(site,))
    _user("read-only", UserRole.READ_ONLY_VIEWER, sites=(site,), chat_id=248_012_349)
    alert = _alert(site, device=device, interface=interface)
    deliveries = list(alert.telegram_deliveries.order_by("user_id"))
    sent_messages: list[tuple[str, str]] = []
    acknowledgement_buttons: dict[str, bool] = {}
    opened_message_ids = iter((501, 502, 503))
    monkeypatch.setattr(
        "apps.alerts.telegram_delivery.send_telegram_alert_message",
        lambda *, chat_id, text, alert_id, can_acknowledge: (
            sent_messages.append((chat_id, text)),
            acknowledgement_buttons.__setitem__(chat_id, can_acknowledge),
            next(opened_message_ids),
        )[2],
    )
    monkeypatch.setattr(
        "apps.alerts.telegram_delivery.send_telegram_message",
        lambda *, chat_id, text: sent_messages.append((chat_id, text)),
    )

    client = Client()
    client.force_login(noc)
    response = client.get(reverse("alerts:alert-detail", args=[alert.pk]))

    assert {delivery.user.username for delivery in deliveries} == {
        "north-noc",
        "north-fiber",
        "global-admin",
    }
    assert response.status_code == 200
    api_delivery = response.json()["telegramDeliveries"][0]
    assert api_delivery["event"] == AlertTelegramEvent.OPENED
    assert api_delivery["status"] == AlertTelegramStatus.PENDING
    assert "user" not in api_delivery
    assert "chat_id" not in api_delivery

    assert process_telegram_deliveries(limit=10) == 3
    assert len(sent_messages) == 3
    assert (
        alert.telegram_deliveries.filter(status=AlertTelegramStatus.SENT).count() == 3
    )
    assert acknowledgement_buttons == {
        "248012345": True,
        "248012346": False,
        "248012347": True,
    }
    assert {
        delivery.telegram_message_id
        for delivery in alert.telegram_deliveries.filter(
            event=AlertTelegramEvent.OPENED
        )
    } == {501, 502, 503}
    assert all("&lt;Uplink&gt; down" in text for _, text in sent_messages)
    assert all("&lt;router&gt;" in text for _, text in sent_messages)
    assert all("&amp; not responding" in text for _, text in sent_messages)

    transition_alert(alert.pk, AlertState.RESOLVED, message="The link recovered.")
    resolved = AlertTelegramDelivery.objects.filter(
        alert=alert,
        event=AlertTelegramEvent.RESOLVED,
    )
    assert resolved.count() == 3
    assert process_telegram_deliveries(limit=10) == 3
    assert all(
        "Alert resolved" in text and "The link recovered." in text
        for _, text in sent_messages[-3:]
    )


def test_delivery_retries_then_reports_sanitized_terminal_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    site = Site.objects.create(name="North")
    user = _user("north-noc", UserRole.NOC_LEAD, sites=(site,), chat_id=248_012_345)
    alert = _alert(site)
    delivery = AlertTelegramDelivery.objects.get(alert=alert, user=user)
    failure = TelegramTransportError("bot_token=must-not-be-stored")

    def fail_to_send(
        *,
        chat_id: str,
        text: str,
        alert_id: int,
        can_acknowledge: bool,
    ) -> None:
        raise failure

    monkeypatch.setattr(
        "apps.alerts.telegram_delivery.send_telegram_alert_message",
        fail_to_send,
    )
    now = timezone.now()
    for attempt in range(1, MAX_ATTEMPTS + 1):
        delivery.refresh_from_db()
        scheduled_at = delivery.next_attempt_at or now
        assert process_telegram_deliveries(limit=1, now=scheduled_at) == 1
        delivery.refresh_from_db()
        assert delivery.attempts == attempt
        assert delivery.status == (
            AlertTelegramStatus.FAILED
            if attempt == MAX_ATTEMPTS
            else AlertTelegramStatus.PENDING
        )
        assert delivery.last_error == "TelegramTransportError"
        assert "must-not-be-stored" not in delivery.last_error

    client = Client()
    client.force_login(user)
    response = client.get(reverse("alerts:alert-detail", args=[alert.pk]))
    api_delivery = response.json()["telegramDeliveries"][0]
    assert api_delivery["status"] == AlertTelegramStatus.FAILED
    assert api_delivery["lastError"] == "TelegramTransportError"
    assert api_delivery["nextAttemptAt"] is None


def test_lost_site_access_cancels_queued_delivery(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    site = Site.objects.create(name="North")
    user = _user("north-noc", UserRole.NOC_LEAD, sites=(site,), chat_id=248_012_345)
    alert = _alert(site)
    delivery = AlertTelegramDelivery.objects.get(alert=alert, user=user)
    user.sites.clear()
    send_message = monkeypatch.setattr(
        "apps.alerts.telegram_delivery.send_telegram_message",
        lambda **kwargs: pytest.fail("A revoked user must not receive an alert."),
    )
    assert send_message is None

    assert process_telegram_deliveries(limit=1) == 1
    delivery.refresh_from_db()
    assert delivery.status == AlertTelegramStatus.CANCELLED
    assert delivery.last_error == "Telegram account is no longer linked."


def test_web_acknowledgement_edits_sent_telegram_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    site = Site.objects.create(name="North")
    operator = _user(
        "north-noc",
        UserRole.NOC_LEAD,
        sites=(site,),
        chat_id=248_012_345,
    )
    alert = _alert(site)
    edits: list[tuple[str, int, str]] = []
    monkeypatch.setattr(
        "apps.alerts.telegram_delivery.send_telegram_alert_message",
        lambda **kwargs: 704,
    )
    monkeypatch.setattr(
        "apps.alerts.telegram_delivery.edit_telegram_alert_message",
        lambda *, chat_id, message_id, text: edits.append((chat_id, message_id, text)),
    )

    assert process_telegram_deliveries(limit=1) == 1
    opened = AlertTelegramDelivery.objects.get(
        alert=alert,
        user=operator,
        event=AlertTelegramEvent.OPENED,
    )
    assert opened.telegram_message_id == 704

    transition_alert(alert.pk, AlertState.ACKNOWLEDGED, actor=operator)
    acknowledgement = AlertTelegramDelivery.objects.get(
        alert=alert,
        user=operator,
        event=AlertTelegramEvent.ACKNOWLEDGED,
    )
    assert acknowledgement.telegram_message_id == opened.telegram_message_id
    assert process_telegram_deliveries(limit=1) == 1

    acknowledgement.refresh_from_db()
    assert acknowledgement.status == AlertTelegramStatus.SENT
    assert len(edits) == 1
    assert edits[0][0:2] == ("248012345", 704)
    assert "Alert acknowledged" in edits[0][2]
    assert "Acknowledged by: north-noc" in edits[0][2]
