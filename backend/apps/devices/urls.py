from apps.devices import views
from django.urls import path

app_name = "devices"

urlpatterns = [
    path("", views.DeviceListView.as_view(), name="device-list"),
    path("<int:device_id>/", views.DeviceDetailView.as_view(), name="device-detail"),
]
