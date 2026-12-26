from django.conf import settings
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import status
from rest_framework.exceptions import APIException
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.accounts.telegram import (
    TelegramLinkError,
    create_telegram_link,
    unlink_telegram_account,
)


class TelegramUnavailable(APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = "Telegram linking is unavailable."
    default_code = "telegram_unavailable"


@method_decorator(never_cache, name="dispatch")
class TelegramLinkView(APIView):
    permission_classes = (IsAuthenticated,)

    def get(self, request: Request) -> Response:
        user: User = request.user
        return Response(
            {
                "isConfigured": bool(settings.TELEGRAM_BOT_USERNAME),
                "isLinked": user.telegram_chat_id is not None,
                "linkedAt": user.telegram_linked_at,
            }
        )

    def post(self, request: Request) -> Response:
        try:
            link_url, expires_at = create_telegram_link(request.user.pk)
        except TelegramLinkError as error:
            raise TelegramUnavailable(str(error)) from error
        return Response(
            {"linkUrl": link_url, "expiresAt": expires_at},
            status=status.HTTP_201_CREATED,
        )

    def delete(self, request: Request) -> Response:
        unlink_telegram_account(request.user.pk)
        return Response(status=status.HTTP_204_NO_CONTENT)
