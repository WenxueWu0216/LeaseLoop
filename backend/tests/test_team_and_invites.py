"""Invite-based provisioning, role changes, deprovisioning and the access log."""

import re
from datetime import timedelta

import pytest
from django.conf import settings
from django.core import mail
from django.utils import timezone
from freezegun import freeze_time
from rest_framework.test import APIClient

from apps.accounts.models import Invitation, Membership, User
from apps.audit.models import AccessChange

from .factories import MembershipFactory, UserFactory

pytestmark = pytest.mark.django_db

Role = Membership.Role


def invite(client, email="new.hire@example.com", role="LEASING_AGENT"):
    return client.post("/api/invitations/", {"email": email, "role": role}, format="json")


def token_from_last_email() -> str:
    match = re.search(r"/invite/([\w-]+)", mail.outbox[-1].body)
    assert match, mail.outbox[-1].body
    return match.group(1)


def accept(token, client=None, **body):
    client = client or APIClient()
    return client.post(f"/api/auth/invitations/{token}/accept/", body, format="json")


def login(email, password):
    client = APIClient()
    resp = client.post("/api/auth/login/", {"email": email, "password": password}, format="json")
    assert resp.status_code == 200, resp.data
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
    return client


# --- sending invites ---


def test_owner_invite_emails_a_link_and_stores_only_a_hash(
    owner_client, owner, org, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        resp = invite(owner_client, email="New.Hire@Example.com")
    assert resp.status_code == 201
    assert resp.data["email"] == "new.hire@example.com"
    assert resp.data["status"] == "pending"
    assert "token" not in resp.data and "token_hash" not in resp.data

    assert len(mail.outbox) == 1 and mail.outbox[0].to == ["new.hire@example.com"]
    token = token_from_last_email()
    assert mail.outbox[0].body.count(settings.FRONTEND_URL) == 1
    inv = Invitation.objects.get()
    assert inv.token_hash != token and token not in inv.token_hash
    expected = timezone.now() + timedelta(hours=settings.INVITE_TTL_HOURS)
    assert abs(inv.expires_at - expected) < timedelta(seconds=5)

    log = AccessChange.objects.get()
    assert (log.action, log.actor, log.target_email, log.from_role, log.to_role) == (
        "invite_sent",
        owner,
        "new.hire@example.com",
        "",
        "LEASING_AGENT",
    )
    assert log.organization == org


def test_cannot_invite_existing_member_or_duplicate_pending_invite(owner_client, agent):
    assert invite(owner_client, email=agent.email.upper()).status_code == 400
    assert invite(owner_client).status_code == 201
    assert invite(owner_client).status_code == 400


def test_invite_role_must_be_a_real_role(owner_client):
    assert invite(owner_client, role="SUPERUSER").status_code == 400


@pytest.mark.parametrize("who", ["manager_client", "agent_client", "read_only_client"])
def test_only_owners_can_invite_list_or_revoke(request, owner_client, who):
    client = request.getfixturevalue(who)
    pending = invite(owner_client).data["id"]
    assert invite(client, email="x@example.com").status_code == 403
    assert client.get("/api/invitations/").status_code == 403
    assert client.delete(f"/api/invitations/{pending}/").status_code == 403
    assert Invitation.objects.get(pk=pending).status == "pending"


def test_list_shows_pending_by_default_and_all_on_request(owner_client):
    first = invite(owner_client, email="a@example.com").data["id"]
    invite(owner_client, email="b@example.com")
    owner_client.delete(f"/api/invitations/{first}/")
    assert [r["email"] for r in owner_client.get("/api/invitations/").data["results"]] == [
        "b@example.com"
    ]
    rows = owner_client.get("/api/invitations/?status=all").data["results"]
    assert {r["email"]: r["status"] for r in rows} == {
        "a@example.com": "revoked",
        "b@example.com": "pending",
    }


# --- accepting invites ---


def test_new_person_accepts_and_is_signed_in_with_the_invited_role(
    owner_client, org, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        invite(owner_client, role="READ_ONLY")
    token = token_from_last_email()

    preview = APIClient().get(f"/api/auth/invitations/{token}/")
    assert preview.status_code == 200
    assert preview.data["organization"] == org.name
    assert preview.data["role"] == "READ_ONLY" and preview.data["status"] == "pending"
    assert preview.data["account_exists"] is False

    resp = accept(token, password="a-long-new-passphrase", first_name="Nia")
    assert resp.status_code == 201, resp.data
    assert resp.data["role"] == "READ_ONLY" and resp.data["access"]
    assert settings.JWT_REFRESH_COOKIE in resp.cookies

    user = User.objects.get(email="new.hire@example.com")
    assert user.first_name == "Nia" and user.check_password("a-long-new-passphrase")
    assert Membership.objects.get(user=user).role == "READ_ONLY"
    inv = Invitation.objects.get()
    assert inv.status == "accepted" and inv.accepted_by == user

    log = AccessChange.objects.filter(action="invite_accepted").get()
    assert (log.actor, log.target_user, log.from_role, log.to_role) == (
        user,
        user,
        "",
        "READ_ONLY",
    )

    me = APIClient()
    me.credentials(HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
    assert me.get("/api/auth/me/").data["memberships"][0]["role"] == "READ_ONLY"


def test_invite_token_works_once(owner_client, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        invite(owner_client)
    token = token_from_last_email()
    assert accept(token, password="a-long-new-passphrase").status_code == 201
    again = accept(token, password="a-long-new-passphrase")
    assert again.status_code == 410
    assert Membership.objects.filter(user__email="new.hire@example.com").count() == 1


def test_expired_invite_cannot_be_accepted(owner_client, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        invite(owner_client)
    token = token_from_last_email()
    with freeze_time(timezone.now() + timedelta(hours=settings.INVITE_TTL_HOURS, seconds=1)):
        assert APIClient().get(f"/api/auth/invitations/{token}/").data["status"] == "expired"
        assert accept(token, password="a-long-new-passphrase").status_code == 410
    assert not User.objects.filter(email="new.hire@example.com").exists()


def test_revoked_invite_cannot_be_accepted_and_revocation_is_logged(
    owner_client, owner, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        inv_id = invite(owner_client, role="PROPERTY_MANAGER").data["id"]
    token = token_from_last_email()
    assert owner_client.delete(f"/api/invitations/{inv_id}/").status_code == 204
    assert owner_client.delete(f"/api/invitations/{inv_id}/").status_code == 400
    assert accept(token, password="a-long-new-passphrase").status_code == 410
    log = AccessChange.objects.get(action="invite_revoked")
    assert (log.actor, log.from_role, log.to_role) == (owner, "PROPERTY_MANAGER", "")


def test_unknown_token_is_404():
    assert APIClient().get("/api/auth/invitations/not-a-token/").status_code == 404
    assert accept("not-a-token", password="whatever-long-pw").status_code == 404


def test_weak_password_is_rejected_and_creates_nothing(
    owner_client, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        invite(owner_client)
    resp = accept(token_from_last_email(), password="123")
    assert resp.status_code == 400 and "password" in resp.data
    assert not User.objects.filter(email="new.hire@example.com").exists()
    assert Invitation.objects.get().status == "pending"


def test_existing_account_must_prove_its_password(
    owner_client, other_org, django_capture_on_commit_callbacks
):
    person = MembershipFactory(organization=other_org, user__email="new.hire@example.com").user
    with django_capture_on_commit_callbacks(execute=True):
        invite(owner_client)
    token = token_from_last_email()
    assert APIClient().get(f"/api/auth/invitations/{token}/").data["account_exists"] is True

    wrong = accept(token, password="not-their-password")
    assert wrong.status_code == 401
    assert person.memberships.count() == 1
    person.refresh_from_db()
    assert person.check_password("pass1234!")  # the invite can't be used to reset it

    assert accept(token, password="pass1234!").status_code == 201
    assert person.memberships.count() == 2


def test_signed_in_user_accepts_without_a_password(
    owner_client, other_org, api_for, django_capture_on_commit_callbacks
):
    person = MembershipFactory(organization=other_org, user__email="new.hire@example.com").user
    with django_capture_on_commit_callbacks(execute=True):
        invite(owner_client)
    client = login(person.email, "pass1234!")
    resp = accept(token_from_last_email(), client=client)
    assert resp.status_code == 201 and resp.data["access"] is None


def test_signed_in_as_someone_else_cannot_take_the_invite(
    owner_client, agent, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        invite(owner_client, role="OWNER")
    resp = accept(token_from_last_email(), client=login(agent.email, "pass1234!"))
    assert resp.status_code == 403
    assert agent.memberships.get().role == "LEASING_AGENT"
    assert Invitation.objects.get().status == "pending"


# --- role changes ---


def test_owner_changes_a_role_and_it_applies_on_the_next_request(owner_client, agent, org):
    from .factories import ProspectFactory

    ProspectFactory(organization=org, assigned_agent=UserFactory())
    agent_api = login(agent.email, "pass1234!")
    assert agent_api.get("/api/prospects/").data["count"] == 0  # someone else's lead

    membership = agent.memberships.get()
    resp = owner_client.patch(
        f"/api/memberships/{membership.pk}/", {"role": "PROPERTY_MANAGER"}, format="json"
    )
    assert resp.status_code == 200 and resp.data["role"] == "PROPERTY_MANAGER"
    assert agent_api.get("/api/prospects/").data["count"] == 1  # same token, new role

    log = AccessChange.objects.get(action="role_changed")
    assert (log.target_user, log.from_role, log.to_role) == (
        agent,
        "LEASING_AGENT",
        "PROPERTY_MANAGER",
    )


def test_setting_the_same_role_logs_nothing(owner_client, agent):
    membership = agent.memberships.get()
    owner_client.patch(
        f"/api/memberships/{membership.pk}/", {"role": "LEASING_AGENT"}, format="json"
    )
    assert not AccessChange.objects.exists()


def test_last_owner_cannot_be_demoted_or_removed(owner_client, owner, org):
    mine = owner.memberships.get()
    url = f"/api/memberships/{mine.pk}/"
    assert owner_client.patch(url, {"role": "READ_ONLY"}, format="json").status_code == 400
    assert owner_client.delete(url).status_code == 400
    assert Membership.objects.get(pk=mine.pk).role == "OWNER"

    MembershipFactory(organization=org, role=Role.OWNER)
    assert owner_client.patch(url, {"role": "READ_ONLY"}, format="json").status_code == 200


# --- deprovisioning ---


def test_removing_a_member_revokes_their_tokens_immediately(owner_client, agent, org):
    api = APIClient()
    resp = api.post(
        "/api/auth/login/", {"email": agent.email, "password": "pass1234!"}, format="json"
    )
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
    assert api.get("/api/prospects/").status_code == 200

    membership = agent.memberships.get()
    assert owner_client.delete(f"/api/memberships/{membership.pk}/").status_code == 204

    assert api.get("/api/prospects/").status_code == 401  # access token is dead now
    api.credentials()
    assert api.post("/api/auth/refresh/").status_code == 401  # and so is the refresh cookie
    assert not Membership.objects.filter(pk=membership.pk).exists()

    log = AccessChange.objects.get(action="member_removed")
    assert (log.target_user, log.target_email, log.from_role, log.to_role) == (
        agent,
        agent.email,
        "LEASING_AGENT",
        "",
    )


def test_removed_member_can_sign_back_in_to_their_other_orgs(owner_client, agent, org, other_org):
    MembershipFactory(user=agent, organization=other_org)
    owner_client.delete(f"/api/memberships/{agent.memberships.get(organization=org).pk}/")
    api = login(agent.email, "pass1234!")
    assert api.get("/api/prospects/").status_code == 200  # only other_org is left
    assert [m["organization"]["id"] for m in api.get("/api/auth/me/").data["memberships"]] == [
        other_org.pk
    ]


# --- the access log ---


def test_access_log_is_owner_only_and_scoped_to_the_org(
    owner_client, manager_client, agent_client, read_only_client, api_for, other_org
):
    invite(owner_client)
    other_owner = MembershipFactory(organization=other_org, role=Role.OWNER).user
    invite(api_for(other_owner), email="theirs@example.com")

    rows = owner_client.get("/api/access-log/").data["results"]
    assert [r["target_email"] for r in rows] == ["new.hire@example.com"]
    assert set(rows[0]) >= {"actor_email", "target_email", "from_role", "to_role", "timestamp"}
    for client in (manager_client, agent_client, read_only_client):
        assert client.get("/api/access-log/").status_code == 403
    foreign = AccessChange.objects.get(target_email="theirs@example.com")
    assert owner_client.get(f"/api/access-log/{foreign.pk}/").status_code == 404


def test_access_log_is_append_only(owner_client):
    invite(owner_client)
    row = AccessChange.objects.get()
    row.to_role = "OWNER"
    with pytest.raises(RuntimeError):
        row.save()
    with pytest.raises(RuntimeError):
        row.delete()
    assert owner_client.delete(f"/api/access-log/{row.pk}/").status_code == 405
