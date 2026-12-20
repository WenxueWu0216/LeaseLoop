"""OpenAPI: document the versioned JWT authenticator like simplejwt's own."""

from drf_spectacular.contrib.rest_framework_simplejwt import SimpleJWTScheme


class VersionedJWTScheme(SimpleJWTScheme):
    target_class = "apps.accounts.tokens.VersionedJWTAuthentication"
    name = "jwtAuth"
