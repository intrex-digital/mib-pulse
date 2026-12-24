import json
from types import SimpleNamespace

import pytest
from apps.accounts.models import Site, User, UserRole
from apps.audit.admin import AuditEventAdmin
from apps.audit.models import AuditEvent
from apps.audit.services import record_event
from django.contrib import admin
from django.core.exceptions import ValidationError
from django.db import NotSupportedError
from django.test import Client, RequestFactory
from django.urls import reverse

pytestmark = pytest.mark.django_db


def test_successful_login_and_logout_are_audited() -> None:
    user = User.objects.create_user(
        username="operator",
        email="",
        password="a-strong-password",
    )
    client = Client()

    login_response = client.post(
        reverse("accounts:login"),
        data=json.dumps({"identifier": "operator", "password": "a-strong-password"}),
        content_type="application/json",
    )
    logout_response = client.post(
        reverse("accounts:logout"),
        data="{}",
        content_type="application/json",
    )

    assert login_response.status_code == 200
    assert logout_response.status_code == 204
    events = list(AuditEvent.objects.order_by("action"))
    assert [
        (
            event.action,
            event.actor_id,
            event.actor_username,
            event.target_id,
            event.target_label,
        )
        for event in events
    ] == [
        ("auth.login", str(user.pk), "operator", str(user.pk), "operator"),
        ("auth.logout", str(user.pk), "operator", str(user.pk), "operator"),
    ]


def test_audit_events_are_append_only_and_allow_actorless_events() -> None:
    event = record_event(action="system.started")

    assert event.actor_id == ""
    assert event.actor_username == ""

    with pytest.raises(ValidationError, match="append-only"):
        event.save()
    with pytest.raises(ValidationError, match="append-only"):
        event.delete()
    with pytest.raises(NotSupportedError, match="append-only"):
        AuditEvent.objects.filter(pk=event.pk).update(action="changed")
    with pytest.raises(NotSupportedError, match="append-only"):
        AuditEvent.objects.filter(pk=event.pk).delete()

    forged_existing_event = AuditEvent(pk=event.pk, action="overwritten")
    with pytest.raises(ValidationError, match="append-only"):
        forged_existing_event.save()
    assert AuditEvent.objects.get(pk=event.pk).action == "system.started"


def test_audit_event_details_reject_sensitive_field_names() -> None:
    with pytest.raises(ValueError, match="Sensitive fields"):
        record_event(
            action="user.updated",
            details={"nested": [{"api_token": "must-not-be-recorded"}]},
        )


def test_user_role_and_site_assignment_changes_are_audited() -> None:
    actor = User.objects.create_user(
        username="admin",
        email="",
        password="a-strong-password",
        role=UserRole.SUPER_ADMIN,
    )
    target = User.objects.create_user(
        username="operator",
        email="",
        password="a-strong-password",
    )
    north = Site.objects.create(name="North")
    south = Site.objects.create(name="South")
    target.sites.add(north)
    target.role = UserRole.NOC_LEAD
    request = RequestFactory().post("/admin/")
    request.user = actor
    user_admin = admin.site._registry[User]

    user_admin.save_model(
        request,
        target,
        SimpleNamespace(changed_data=["role"]),
        change=True,
    )
    form = SimpleNamespace(
        instance=target,
        cleaned_data={"sites": [south]},
        save_m2m=lambda: target.sites.set([south]),
    )
    user_admin.save_related(request, form, [], change=True)

    events = list(
        AuditEvent.objects.filter(target_type="user", target_id=str(target.pk))
    )
    assert {event.action for event in events} == {
        "user.role_changed",
        "user.sites_changed",
    }
    assert next(
        event for event in events if event.action == "user.role_changed"
    ).details == {
        "old_role": UserRole.READ_ONLY_VIEWER,
        "new_role": UserRole.NOC_LEAD,
    }
    assert next(
        event for event in events if event.action == "user.sites_changed"
    ).details == {
        "added_site_ids": [south.pk],
        "removed_site_ids": [north.pk],
    }
    assert all(event.actor_id == str(actor.pk) for event in events)


def test_site_admin_changes_are_audited() -> None:
    actor = User.objects.create_user(
        username="admin",
        email="",
        password="a-strong-password",
        role=UserRole.SUPER_ADMIN,
    )
    request = RequestFactory().post("/admin/")
    request.user = actor
    site_admin = admin.site._registry[Site]
    site = Site(name="North")

    site_admin.save_model(request, site, SimpleNamespace(changed_data=[]), False)
    site.name = "North Depot"
    site.is_active = False
    site_admin.save_model(request, site, SimpleNamespace(changed_data=[]), True)

    events = list(
        AuditEvent.objects.filter(target_type="site", target_id=str(site.pk)).order_by(
            "pk"
        )
    )
    assert [event.action for event in events] == ["site.created", "site.updated"]
    assert events[1].details == {
        "old_name": "North",
        "new_name": "North Depot",
        "old_is_active": True,
        "new_is_active": False,
    }


def test_audit_admin_is_super_admin_read_only() -> None:
    audit_admin: AuditEventAdmin = admin.site._registry[AuditEvent]
    viewer = User(role=UserRole.READ_ONLY_VIEWER)
    super_admin = User(role=UserRole.SUPER_ADMIN)

    assert not audit_admin.has_module_permission(SimpleNamespace(user=viewer))
    request = SimpleNamespace(user=super_admin)
    assert audit_admin.has_module_permission(request)
    assert audit_admin.has_view_permission(request)
    assert not audit_admin.has_add_permission(request)
    assert not audit_admin.has_change_permission(request)
    assert not audit_admin.has_delete_permission(request)
