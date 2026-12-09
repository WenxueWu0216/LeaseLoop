"""OpenID Connect sign-in (authorization code flow with PKCE).

Works with any standards-compliant provider; the repo ships a local Keycloak realm
(docker compose --profile sso) and the same settings work for Google.

Flow:
1. ``/api/auth/oidc/login/`` stores state, nonce and the PKCE verifier in a short-lived
   signed HttpOnly cookie and redirects to the provider.
2. The provider redirects back to ``/api/auth/oidc/callback/``. The state must match
   the cookie (so nobody can log a victim into the attacker's account), the code is
   exchanged with the client secret and the PKCE verifier, and the ID token's
   signature (provider JWKS), issuer, audience, expiry and nonce are checked.
3. The user is found by (issuer, subject), or linked once by *verified* email. People
   without an account get one only if they hold a pending invite: SSO never grants
   membership of an organization on its own.
4. The usual refresh cookie is set and the browser lands back in the app, which picks
   up the session with ``/api/auth/refresh/`` exactly as after a page reload.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from dataclasses import dataclass
from urllib.parse import urlencode

import jwt
import requests
from django.conf import settings
from django.core import signing
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from .models import ExternalIdentity, Invitation, User

STATE_COOKIE = "ll_oidc"
STATE_COOKIE_PATH = "/api/auth/oidc/"
STATE_MAX_AGE = 600
STATE_SALT = "leaseloop.oidc.state"
HTTP_TIMEOUT = 5
CACHE_SECONDS = 3600
# Asymmetric algorithms only: "none" and HS* (keyed with the client secret) are refused.
ALLOWED_ALGS = {"RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384"}
LEEWAY_SECONDS = 30


class OIDCError(Exception):
    """A sign-in failure. ``code`` is safe to show the user (it goes in the URL)."""

    def __init__(self, code: str, detail: str = ""):
        self.code = code
        super().__init__(detail or code)


# --- HTTP (module-level so tests can replace them) --------------------------------------


def http_get_json(url: str) -> dict:
    resp = requests.get(url, timeout=HTTP_TIMEOUT)
    resp.raise_for_status()
    return resp.json()


def http_post_form(url: str, data: dict) -> dict:
    resp = requests.post(
        url, data=data, timeout=HTTP_TIMEOUT, headers={"Accept": "application/json"}
    )
    if resp.status_code >= 400:
        raise OIDCError("token_exchange_failed", f"{resp.status_code}: {resp.text[:200]}")
    return resp.json()


# --- provider metadata ------------------------------------------------------------------


def provider_config() -> dict:
    key = f"oidc:config:{settings.OIDC_DISCOVERY_URL}"
    config = cache.get(key)
    if config is None:
        try:
            config = http_get_json(settings.OIDC_DISCOVERY_URL)
        except (requests.RequestException, ValueError) as exc:
            raise OIDCError("provider_unavailable", str(exc)) from exc
        for field in ("issuer", "authorization_endpoint", "token_endpoint", "jwks_uri"):
            if not config.get(field):
                raise OIDCError("provider_misconfigured", f"discovery has no {field}")
        cache.set(key, config, CACHE_SECONDS)
    return config


def _jwks(config: dict, *, refresh: bool = False) -> dict:
    key = f"oidc:jwks:{config['jwks_uri']}"
    keys = None if refresh else cache.get(key)
    if keys is None:
        try:
            keys = http_get_json(config["jwks_uri"])
        except (requests.RequestException, ValueError) as exc:
            raise OIDCError("provider_unavailable", str(exc)) from exc
        cache.set(key, keys, CACHE_SECONDS)
    return keys


def _signing_key(config: dict, kid: str | None):
    for refresh in (False, True):  # a new kid means the provider rotated keys: refetch once
        jwk_set = jwt.PyJWKSet.from_dict(_jwks(config, refresh=refresh))
        for jwk in jwk_set.keys:
            if kid is None or jwk.key_id == kid:
                return jwk.key
    raise OIDCError("invalid_id_token", f"no signing key {kid!r}")


# --- the flow ---------------------------------------------------------------------------


@dataclass
class LoginState:
    state: str
    nonce: str
    verifier: str
    next: str

    def dumps(self) -> str:
        return signing.dumps(self.__dict__, salt=STATE_SALT)

    @classmethod
    def loads(cls, raw: str | None) -> LoginState:
        if not raw:
            raise OIDCError("state_missing")
        try:
            return cls(**signing.loads(raw, salt=STATE_SALT, max_age=STATE_MAX_AGE))
        except (signing.BadSignature, TypeError) as exc:  # includes SignatureExpired
            raise OIDCError("state_invalid") from exc


def safe_next(value: str | None) -> str:
    """Only same-origin paths: no scheme, no host, no protocol-relative //evil."""
    if value and value.startswith("/") and not value.startswith("//") and "\\" not in value:
        return value
    return "/inbox"


def pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def begin(next_path: str | None) -> tuple[str, LoginState]:
    """Return the provider URL to redirect to and the state to keep in the cookie."""
    config = provider_config()
    login_state = LoginState(
        state=secrets.token_urlsafe(32),
        nonce=secrets.token_urlsafe(32),
        verifier=secrets.token_urlsafe(64),
        next=safe_next(next_path),
    )
    query = urlencode(
        {
            "response_type": "code",
            "client_id": settings.OIDC_CLIENT_ID,
            "redirect_uri": settings.OIDC_REDIRECT_URI,
            "scope": settings.OIDC_SCOPES,
            "state": login_state.state,
            "nonce": login_state.nonce,
            "code_challenge": pkce_challenge(login_state.verifier),
            "code_challenge_method": "S256",
        }
    )
    return f"{config['authorization_endpoint']}?{query}", login_state


def verify_id_token(id_token: str, nonce: str) -> dict:
    config = provider_config()
    try:
        header = jwt.get_unverified_header(id_token)
    except jwt.PyJWTError as exc:
        raise OIDCError("invalid_id_token", str(exc)) from exc
    alg = header.get("alg")
    if alg not in ALLOWED_ALGS:
        raise OIDCError("invalid_id_token", f"algorithm {alg!r} not allowed")
    key = _signing_key(config, header.get("kid"))
    try:
        claims = jwt.decode(
            id_token,
            key=key,
            algorithms=[alg],
            audience=settings.OIDC_CLIENT_ID,
            issuer=config["issuer"],
            leeway=LEEWAY_SECONDS,
            options={"require": ["exp", "iat", "iss", "aud", "sub"]},
        )
    except jwt.PyJWTError as exc:
        raise OIDCError("invalid_id_token", str(exc)) from exc
    if not hmac.compare_digest(str(claims.get("nonce", "")), nonce):
        raise OIDCError("invalid_id_token", "nonce mismatch")
    audiences = claims["aud"] if isinstance(claims["aud"], list) else [claims["aud"]]
    if len(audiences) > 1 and claims.get("azp") != settings.OIDC_CLIENT_ID:
        raise OIDCError("invalid_id_token", "azp mismatch")
    return claims


def complete(params: dict, raw_state: str | None) -> tuple[User, str]:
    """Handle the provider's redirect. Returns the user and where to send them."""
    login_state = LoginState.loads(raw_state)
    if not hmac.compare_digest(str(params.get("state", "")), login_state.state):
        raise OIDCError("state_mismatch")
    if params.get("error"):
        raise OIDCError("provider_denied", str(params.get("error")))
    code = params.get("code")
    if not code:
        raise OIDCError("missing_code")
    config = provider_config()
    tokens = http_post_form(
        config["token_endpoint"],
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": settings.OIDC_REDIRECT_URI,
            "client_id": settings.OIDC_CLIENT_ID,
            "client_secret": settings.OIDC_CLIENT_SECRET,
            "code_verifier": login_state.verifier,
        },
    )
    if not tokens.get("id_token"):
        raise OIDCError("invalid_id_token", "no id_token in token response")
    claims = verify_id_token(tokens["id_token"], login_state.nonce)
    return resolve_user(claims, config["issuer"]), login_state.next


def _email_verified(claims: dict) -> bool:
    value = claims.get("email_verified")
    return value is True or (isinstance(value, str) and value.lower() == "true")


@transaction.atomic
def resolve_user(claims: dict, issuer: str) -> User:
    identity = (
        ExternalIdentity.objects.select_related("user")
        .filter(issuer=issuer, subject=claims["sub"])
        .first()
    )
    if identity is not None:
        user = identity.user
    else:
        email = (claims.get("email") or "").strip().lower()
        if not email or not _email_verified(claims):
            raise OIDCError("email_not_verified")
        user = User.objects.filter(email__iexact=email).first()
        if user is None:
            if not Invitation.objects.pending().filter(email__iexact=email).exists():
                raise OIDCError("no_account")
            user = User.objects.create_user(
                email=email,
                password=None,  # unusable: this account signs in through the provider
                first_name=(claims.get("given_name") or "")[:150],
                last_name=(claims.get("family_name") or "")[:150],
            )
        identity = ExternalIdentity.objects.create(user=user, issuer=issuer, subject=claims["sub"])
    if not user.is_active:
        raise OIDCError("account_disabled")
    identity.last_login_at = timezone.now()
    identity.save(update_fields=["last_login_at", "updated_at"])
    return user
