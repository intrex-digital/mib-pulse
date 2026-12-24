from django.test import Client
from django.urls import reverse


def test_admin_redirects_anonymous_user(client: Client) -> None:
    response = client.get(reverse("admin:index"))

    assert response.status_code == 302
    assert response.headers["Location"].startswith(reverse("admin:login"))
