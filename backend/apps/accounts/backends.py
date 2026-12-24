from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.models import AbstractBaseUser
from django.http import HttpRequest

from apps.accounts.services import authenticate_with_limit


class UsernameOrEmailBackend(ModelBackend):
    def authenticate(
        self,
        request: HttpRequest | None,
        username: str | None = None,
        password: str | None = None,
        **kwargs: object,
    ) -> AbstractBaseUser | None:
        identifier = username or kwargs.get("identifier")
        if not isinstance(identifier, str) or not isinstance(password, str):
            return None
        return authenticate_with_limit(request, identifier, password)
