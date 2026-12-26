from django.urls import path

from apps.alerts import views

app_name = "alerts"

urlpatterns = [
    path("rules/", views.AlertRuleListView.as_view(), name="rule-list"),
    path(
        "rules/<int:rule_id>/",
        views.AlertRuleDetailView.as_view(),
        name="rule-detail",
    ),
    path("", views.AlertListView.as_view(), name="alert-list"),
    path(
        "<int:alert_id>/acknowledge/",
        views.AlertAcknowledgeView.as_view(),
        name="alert-acknowledge",
    ),
    path("<int:alert_id>/", views.AlertDetailView.as_view(), name="alert-detail"),
    path(
        "<int:alert_id>/history/",
        views.AlertHistoryListView.as_view(),
        name="alert-history",
    ),
]
