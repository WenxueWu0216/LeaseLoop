"""OpenID Connect sign-in against a fake provider with real RSA-signed ID tokens."""

import time
from urllib.parse import parse_qs, urlparse

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from django.conf import settings
from django.test import override_settings
from rest_framework.test import APIClient

from apps.accounts import oidc
from apps.accounts.models import ExternalIdentity, Invitation, User
from apps.audit.models import AuditEvent

from .factories import MembershipFactory, OrganizationFactory

pytestmark = pytest.mark.django_db

ISSUER = "http://idp.test/realms/leaseloop"
CLIENT_ID = "leaseloop"
DISCOVERY = f"{ISSUER}/.well-known/openid-configuration"
OIDC_SETTINGS = {
    "OIDC_ENABLED": True,
    "OIDC_DISCOVERY_URL": DISCOVERY,
    "OIDC_CLIENT_ID": CLIENT_ID,
    "OIDC_CLIENT_SECRET": "test-client-secret-" + "s" * 32,
    "OIDC_REDIRECT_URI": "http://testserver/api/auth/oidc/callback/",
}


class FakeProvider:
    """Discovery, JWKS and token endpoints, signing ID tokens with its own RSA key."""

    def __init__(self):
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.kid = "key-1"
        self.claims: dict = {}
        self.token_requests: list[dict] = []
        self.sign_with = None  # override the signing key to simulate forgery
        self.alg = "RS256"

    def jwks(self):
        public = jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
        return {"keys": [{**public, "kid": self.kid, "use": "sig", "alg": "RS256"}]}

    def get_json(self, url):
        if url == DISCOVERY:
            return {
                "issuer": ISSUER,
                "authorization_endpoint": f"{ISSUER}/auth",
                "token_endpoint": f"{ISSUER}/token",
                "jwks_uri": f"{ISSUER}/certs",
            }
        if url == f"{ISSUER}/certs":
            return self.jwks()
        raise AssertionError(f"unexpected GET {url}")

    def post_form(self, url, data):
        assert url == f"{ISSUER}/token"
        self.token_requests.append(data)
        if data.get("code") != "good-code":
            raise oidc.OIDCError("token_exchange_failed")
        return {"id_token": self.id_token(), "access_token": "opaque"}

    def id_token(self):
        now = int(time.time())
        claims = {
            "iss": ISSUER,
            "aud": CLIENT_ID,
            "sub": "subject-123",
            "iat": now,
            "exp": now + 300,
            "nonce": self.nonce,
            "email": "pat@example.com",
            "email_verified": True,
            "given_name": "Pat",
            "family_name": "Lee",
            **self.claims,
        }
        claims = {k: v for k, v in claims.items() if v is not None}
        key = self.sign_with or self.key
        return jwt.encode(claims, key, algorithm=self.alg, headers={"kid": self.kid})


@pytest.fixture
def idp(monkeypatch):
    provider = FakeProvider()
    monkeypatch.setattr(oidc, "http_get_json", provider.get_json)
    monkeypatch.setattr(oidc, "http_post_form", provider.post_form)
    with override_settings(**OIDC_SETTINGS):
        yield provider


def start(client, next_path="/prospects"):
    resp = client.get("/api/auth/oidc/login/", {"next": next_path})
    assert resp.status_code == 302, resp.content
    return resp


def sign_in(idp, client=None, code="good-code", next_path="/prospects", state=None):
    client = client or APIClient()
    resp = start(client, next_path)
    query = parse_qs(urlparse(resp["Location"]).query)
    idp.nonce = query["nonce"][0]
    return client, client.get(
        "/api/auth/oidc/callback/", {"code": code, "state": state or query["state"][0]}
    )


def sso_error(resp) -> str | None:
    if resp.status_code != 302 or not resp["Location"].startswith("/login?"):
        return None
    return parse_qs(urlparse(resp["Location"]).query)["sso_error"][0]


# --- configuration ---


def test_config_endpoint_reports_whether_sso_is_on(db):
    assert APIClient().get("/api/auth/oidc/config/").data == {
        "enabled": False,
        "provider_name": "Keycloak",
    }
    with override_settings(OIDC_ENABLED=True, OIDC_PROVIDER_NAME="Google"):
        assert APIClient().get("/api/auth/oidc/config/").data["enabled"] is True


def test_sso_endpoints_are_404_when_disabled(db):
    assert APIClient().get("/api/auth/oidc/login/").status_code == 404
    assert APIClient().get("/api/auth/oidc/callback/").status_code == 404


# --- the redirect to the provider ---


def test_login_redirects_with_state_nonce_and_pkce(idp):
    client = APIClient()
    resp = start(client)
    url = urlparse(resp["Location"])
    query = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert f"{url.scheme}://{url.netloc}{url.path}" == f"{ISSUER}/auth"
    assert query["client_id"] == CLIENT_ID and query["response_type"] == "code"
    assert query["redirect_uri"] == OIDC_SETTINGS["OIDC_REDIRECT_URI"]
    assert "openid" in query["scope"].split()
    assert query["code_challenge_method"] == "S256" and len(query["code_challenge"]) == 43
    assert len(query["state"]) >= 40 and len(query["nonce"]) >= 40

    cookie = resp.cookies[oidc.STATE_COOKIE]
    assert cookie["httponly"] and cookie["samesite"] == "Lax"
    assert cookie["path"] == oidc.STATE_COOKIE_PATH
    saved = oidc.LoginState.loads(cookie.value)
    assert saved.state == query["state"] and saved.next == "/prospects"
    assert oidc.pkce_challenge(saved.verifier) == query["code_challenge"]


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("/calendar", "/calendar"),
        ("https://evil.example/", "/inbox"),
        ("//evil.example/", "/inbox"),
        ("/\\evil.example", "/inbox"),
        ("", "/inbox"),
        (None, "/inbox"),
    ],
)
def test_next_is_limited_to_same_origin_paths(raw, expected):
    assert oidc.safe_next(raw) == expected


# --- a successful sign-in ---


def test_existing_member_signs_in_and_gets_the_usual_session(idp, org):
    member = MembershipFactory(organization=org, user__email="pat@example.com").user
    client, resp = sign_in(idp)

    assert resp.status_code == 302 and resp["Location"] == "/prospects"
    assert settings.JWT_REFRESH_COOKIE in resp.cookies
    assert resp.cookies[oidc.STATE_COOKIE].value == ""  # state cookie is cleared
    exchange = idp.token_requests[-1]
    assert (
        exchange["client_secret"] == OIDC_SETTINGS["OIDC_CLIENT_SECRET"]
        and exchange["code_verifier"]
    )

    ident = ExternalIdentity.objects.get()
    assert (ident.user, ident.issuer, ident.subject) == (member, ISSUER, "subject-123")

    # The browser then trades the refresh cookie for an access token, as after a reload.
    refreshed = client.post("/api/auth/refresh/")
    assert refreshed.status_code == 200
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {refreshed.data['access']}")
    assert client.get("/api/auth/me/").data["email"] == "pat@example.com"

    login = AuditEvent.objects.get(action="login_success")
    assert login.changes == {"method": "oidc"} and login.organization == org


def test_password_login_keeps_working_for_sso_linked_users(idp, org):
    MembershipFactory(organization=org, user__email="pat@example.com")
    sign_in(idp)
    resp = APIClient().post(
        "/api/auth/login/", {"email": "pat@example.com", "password": "pass1234!"}, format="json"
    )
    assert resp.status_code == 200


def test_returning_user_is_found_by_subject_even_if_email_changed(idp, org):
    member = MembershipFactory(organization=org, user__email="pat@example.com").user
    sign_in(idp)
    idp.claims = {"email": "pat.new@example.com"}
    _, resp = sign_in(idp)
    assert resp["Location"] == "/prospects"
    assert ExternalIdentity.objects.get().user == member


def test_invited_person_without_account_gets_one_but_no_membership_yet(idp, org):
    from datetime import timedelta

    from django.utils import timezone

    Invitation.objects.create(
        organization=org,
        email="pat@example.com",
        role="LEASING_AGENT",
        token_hash="x" * 64,
        expires_at=timezone.now() + timedelta(hours=1),
    )
    _, resp = sign_in(idp, next_path="/invite/abc")
    assert resp["Location"] == "/invite/abc"
    user = User.objects.get(email="pat@example.com")
    assert not user.has_usable_password()
    assert (user.first_name, user.last_name) == ("Pat", "Lee")
    assert not user.memberships.exists()  # membership only comes from accepting the invite


# --- refusals ---


def test_unknown_person_without_invite_is_refused(idp):
    _, resp = sign_in(idp)
    assert sso_error(resp) == "no_account"
    assert not User.objects.exists()
    assert settings.JWT_REFRESH_COOKIE not in resp.cookies


@pytest.mark.parametrize("verified", [False, None, "false"])
def test_unverified_email_is_never_linked(idp, org, verified):
    MembershipFactory(organization=org, user__email="pat@example.com")
    idp.claims = {"email_verified": verified}
    _, resp = sign_in(idp)
    assert sso_error(resp) == "email_not_verified"
    assert not ExternalIdentity.objects.exists()


def test_state_mismatch_is_refused(idp, org):
    MembershipFactory(organization=org, user__email="pat@example.com")
    _, resp = sign_in(idp, state="attacker-state")
    assert sso_error(resp) == "state_mismatch"
    assert idp.token_requests == []  # the code is never even exchanged


def test_callback_without_the_state_cookie_is_refused(idp, org):
    MembershipFactory(organization=org, user__email="pat@example.com")
    resp = APIClient().get("/api/auth/oidc/callback/", {"code": "good-code", "state": "s"})
    assert sso_error(resp) == "state_missing"


def test_tampered_state_cookie_is_refused(idp):
    client = APIClient()
    start(client)
    client.cookies[oidc.STATE_COOKIE] = client.cookies[oidc.STATE_COOKIE].value + "x"
    resp = client.get("/api/auth/oidc/callback/", {"code": "good-code", "state": "s"})
    assert sso_error(resp) == "state_invalid"


def test_bad_code_is_refused(idp, org):
    MembershipFactory(organization=org, user__email="pat@example.com")
    _, resp = sign_in(idp, code="stolen-code")
    assert sso_error(resp) == "token_exchange_failed"


def test_provider_error_is_reported(idp):
    client = APIClient()
    query = parse_qs(urlparse(start(client)["Location"]).query)
    resp = client.get(
        "/api/auth/oidc/callback/", {"error": "access_denied", "state": query["state"][0]}
    )
    assert sso_error(resp) == "provider_denied"


@pytest.mark.parametrize(
    "claims",
    [
        {"iss": "http://evil.test/realms/leaseloop"},
        {"aud": "some-other-client"},
        {"exp": int(time.time()) - 120},
        {"nonce": "replayed-nonce"},
        {"aud": [CLIENT_ID, "other"], "azp": "other"},
        {"sub": None},
    ],
    ids=["issuer", "audience", "expired", "nonce", "azp", "no-sub"],
)
def test_invalid_id_tokens_are_refused(idp, org, claims):
    MembershipFactory(organization=org, user__email="pat@example.com")
    idp.claims = claims
    _, resp = sign_in(idp)
    assert sso_error(resp) == "invalid_id_token"
    assert settings.JWT_REFRESH_COOKIE not in resp.cookies


def test_token_signed_by_another_key_is_refused(idp, org):
    MembershipFactory(organization=org, user__email="pat@example.com")
    idp.sign_with = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    _, resp = sign_in(idp)
    assert sso_error(resp) == "invalid_id_token"


def test_symmetric_algorithm_is_refused(idp, org):
    MembershipFactory(organization=org, user__email="pat@example.com")
    idp.alg = "HS256"
    idp.sign_with = OIDC_SETTINGS["OIDC_CLIENT_SECRET"]  # HS256 keyed with the client secret
    _, resp = sign_in(idp)
    assert sso_error(resp) == "invalid_id_token"


def test_disabled_account_is_refused(idp, org):
    MembershipFactory(organization=org, user__email="pat@example.com", user__is_active=False)
    _, resp = sign_in(idp)
    assert sso_error(resp) == "account_disabled"


def test_sso_alone_never_grants_org_access(idp):
    """A linked user with no membership signs in but can reach no org data."""
    other = OrganizationFactory()
    user = MembershipFactory(organization=other, user__email="pat@example.com").user
    user.memberships.all().delete()
    client, _ = sign_in(idp)
    refreshed = client.post("/api/auth/refresh/")
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {refreshed.data['access']}")
    assert client.get("/api/prospects/").status_code == 403
    assert client.get("/api/prospects/", HTTP_X_ORGANIZATION=str(other.pk)).status_code == 404


def test_removed_members_sso_session_dies_with_their_tokens(idp, org, owner_client):
    member = MembershipFactory(organization=org, user__email="pat@example.com").user
    client, _ = sign_in(idp)
    refreshed = client.post("/api/auth/refresh/")
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {refreshed.data['access']}")
    assert client.get("/api/prospects/").status_code == 200
    owner_client.delete(f"/api/memberships/{member.memberships.get().pk}/")
    assert client.get("/api/prospects/").status_code == 401
