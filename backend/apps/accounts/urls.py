from django.urls import path

from apps.accounts import mfa_views, telegram_views, user_views, views

app_name = "accounts"

urlpatterns = [
    path("csrf/", views.csrf_token, name="csrf"),
    path("session/", views.session_view, name="session"),
    path("login/", views.login_view, name="login"),
    path("login/totp/", mfa_views.verify_login_totp, name="login-totp"),
    path("logout/", views.logout_view, name="logout"),
    path(
        "telegram/link/",
        telegram_views.TelegramLinkView.as_view(),
        name="telegram-link",
    ),
    path("totp/status/", mfa_views.totp_status, name="totp-status"),
    path("totp/setup/", mfa_views.totp_setup, name="totp-setup"),
    path("totp/enable/", mfa_views.totp_enable, name="totp-enable"),
    path("totp/disable/", mfa_views.totp_disable, name="totp-disable"),
    path("users/", user_views.UserManagementView.as_view(), name="users"),
    path(
        "users/<int:user_id>/",
        user_views.UserDetailView.as_view(),
        name="user-detail",
    ),
]
