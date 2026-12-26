from django.urls import path

from apps.system_health.views import SystemHealthView

app_name = "system_health"

urlpatterns = [
    path("health/", SystemHealthView.as_view(), name="health"),
]
