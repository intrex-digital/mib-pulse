"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""

from django.contrib import admin
from django.http import HttpRequest, HttpResponse
from django.urls import include, path
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET


@never_cache
@require_GET
def readiness_check(request: HttpRequest) -> HttpResponse:
    from apps.system_health.services import check_critical_dependencies

    if check_critical_dependencies():
        return HttpResponse("OK", content_type="text/plain")
    return HttpResponse(status=503)


urlpatterns = [
    path("health/ready/", readiness_check, name="readiness"),
    path("api/auth/", include("apps.accounts.urls")),
    path("api/system/", include("apps.system_health.urls")),
    path("api/dashboard/", include("apps.metrics.dashboard_urls")),
    path("api/devices/", include("apps.devices.urls")),
    path("api/alerts/", include("apps.alerts.urls")),
    path("admin/", admin.site.urls),
]
