from apps.devices import views
from django.urls import path

app_name = "devices"

urlpatterns = [
    path("", views.DeviceListView.as_view(), name="device-list"),
    path(
        "<int:device_id>/overview/",
        views.DeviceOverviewView.as_view(),
        name="device-overview",
    ),
    path(
        "<int:device_id>/history/",
        views.DeviceHistoryView.as_view(),
        name="device-history",
    ),
    path("<int:device_id>/", views.DeviceDetailView.as_view(), name="device-detail"),
]
