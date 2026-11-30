from datetime import timedelta

from django.conf import settings
from django.utils import timezone
from rest_framework.authentication import TokenAuthentication
from rest_framework.exceptions import AuthenticationFailed

from .models import SessionToken


class SessionTokenAuthentication(TokenAuthentication):
    """`Authorization: Token <key>` checked against SessionToken, with a lifetime limit.

    The parent class already rejects unknown keys and inactive users.
    """

    model = SessionToken

    def authenticate_credentials(self, key):
        user, token = super().authenticate_credentials(key)
        if timezone.now() - token.created > timedelta(hours=settings.SESSION_TOKEN_TTL_HOURS):
            token.delete()
            raise AuthenticationFailed("Session expired. Please sign in again.")
        return user, token
