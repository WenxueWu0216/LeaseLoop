"""JWTs that can be revoked before they expire.

Each token carries the user's ``token_version`` as the ``ver`` claim. Deprovisioning
bumps the version, so access tokens already handed out fail on their next request
(``VersionedJWTAuthentication``) and refresh tokens fail on their next refresh, on top
of being blacklisted.
"""

from django.contrib.auth import get_user_model
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer, TokenRefreshSerializer
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken

VERSION_CLAIM = "ver"


class VersionedRefreshToken(RefreshToken):
    @classmethod
    def for_user(cls, user):
        token = super().for_user(user)
        token[VERSION_CLAIM] = user.token_version
        return token  # the access token copies the claim from here


def issue_tokens(user) -> tuple[str, str]:
    """(access, refresh) for a user who has just proven who they are."""
    refresh = VersionedRefreshToken.for_user(user)
    return str(refresh.access_token), str(refresh)


def is_current(token, user) -> bool:
    return token.get(VERSION_CLAIM, 0) == user.token_version


class LoginSerializer(TokenObtainPairSerializer):
    token_class = VersionedRefreshToken


class VersionedRefreshSerializer(TokenRefreshSerializer):
    def validate(self, attrs):
        refresh = self.token_class(attrs["refresh"])
        user_id = refresh.payload.get(api_settings.USER_ID_CLAIM)
        user = get_user_model().objects.filter(**{api_settings.USER_ID_FIELD: user_id}).first()
        if user is None or not is_current(refresh, user):
            raise InvalidToken("Token has been revoked.")
        return super().validate(attrs)


class VersionedJWTAuthentication(JWTAuthentication):
    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        if not is_current(validated_token, user):
            raise AuthenticationFailed("Token has been revoked.", code="token_revoked")
        return user


def revoke_all_credentials(user) -> int:
    """Sign the user out everywhere, now. Returns how many refresh tokens were blacklisted.

    - access tokens: rejected from the next request (version bump);
    - refresh tokens: blacklisted, and rejected by version even if one was missed;
    - Django sessions (admin, API docs): the session hash includes the version.
    """
    from django.db.models import F

    type(user).objects.filter(pk=user.pk).update(token_version=F("token_version") + 1)
    user.refresh_from_db(fields=["token_version"])
    live = OutstandingToken.objects.filter(user=user, blacklistedtoken__isnull=True)
    BlacklistedToken.objects.bulk_create(
        [BlacklistedToken(token=t) for t in live], ignore_conflicts=True
    )
    return len(live)
