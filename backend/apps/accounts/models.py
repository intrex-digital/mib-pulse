from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone


class UserRole(models.TextChoices):
    SUPER_ADMIN = "super_admin", "Super Admin"
    NOC_LEAD = "noc_lead", "NOC Lead"
    FIBER_TECH = "fiber_tech", "Fiber Tech"
    IPAM_MANAGER = "ipam_manager", "IPAM Manager"
    READ_ONLY_VIEWER = "read_only_viewer", "Read-Only Viewer"


class Site(models.Model):
    name = models.CharField(max_length=120, unique=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class User(AbstractUser):
    role = models.CharField(
        max_length=32,
        choices=UserRole.choices,
        default=UserRole.READ_ONLY_VIEWER,
    )
    sites = models.ManyToManyField(Site, blank=True, related_name="users")
    totp_secret_encrypted = models.TextField(blank=True)
    totp_pending_secret_encrypted = models.TextField(blank=True)
    totp_pending_expires_at = models.DateTimeField(null=True, blank=True)
    totp_last_step = models.BigIntegerField(null=True, blank=True)
    totp_recovery_code_hashes = models.JSONField(default=list, blank=True)

    class Meta(AbstractUser.Meta):
        constraints = [
            models.UniqueConstraint(
                Lower("email"),
                condition=~models.Q(email=""),
                name="accounts_email_ci_uniq",
            ),
            models.UniqueConstraint(
                Lower("username"),
                name="accounts_username_ci_uniq",
            ),
        ]

    def save(self, *args, **kwargs) -> None:
        if self.email:
            self.email = self.email.strip().casefold()
        super().save(*args, **kwargs)

    @property
    def totp_enabled(self) -> bool:
        return bool(self.totp_secret_encrypted)


class LoginAttempt(models.Model):
    identity_hash = models.CharField(max_length=64, primary_key=True)
    failures = models.PositiveSmallIntegerField(default=0)
    window_started_at = models.DateTimeField(default=timezone.now)
    locked_until = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True, db_index=True)
