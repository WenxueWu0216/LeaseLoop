"""Every permission rule, for every role, on every org-scoped endpoint.

The expected outcome of each (role, endpoint, operation) is derived from one table
written out here by hand, independently of apps/accounts/roles.py, so a change to the
role table that isn't reflected here fails loudly.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.urls import URLPattern, URLResolver, get_resolver
from django.utils import timezone

from apps.accounts.models import Invitation, Membership
from apps.accounts.roles import CAPABILITIES, capabilities_for
from apps.audit.models import AccessChange, AuditEvent
from apps.crm import models as crm

from .factories import (
    ConversationFactory,
    MembershipFactory,
    PropertyPolicyFactory,
    ProspectFactory,
    TourFactory,
    UnitFactory,
)

pytestmark = pytest.mark.django_db

ROLES = ["OWNER", "PROPERTY_MANAGER", "LEASING_AGENT", "READ_ONLY"]
EVERYONE = set(ROLES)
WRITERS = {"OWNER", "PROPERTY_MANAGER", "LEASING_AGENT"}
MANAGERS = {"OWNER", "PROPERTY_MANAGER"}
OWNERS = {"OWNER"}

# resource -> (roles that may read, roles that may write)
RULES = {
    "prospects": (EVERYONE, WRITERS),
    "tours": (EVERYONE, WRITERS),
    "conversations": (EVERYONE, WRITERS),
    "applications": (EVERYONE, WRITERS),
    "leases": (EVERYONE, WRITERS),
    "renewals": (EVERYONE, WRITERS),
    "handoffs": (EVERYONE, WRITERS),
    "properties": (EVERYONE, MANAGERS),
    "units": (EVERYONE, MANAGERS),
    "policies": (EVERYONE, MANAGERS),
    "memberships": (MANAGERS, OWNERS),
    "invitations": (OWNERS, OWNERS),
    "audit-events": (MANAGERS, set()),  # read-only endpoint: nobody writes
    "access-log": (OWNERS, set()),
}

# Detail-route methods each resource supports at all; anything else is 405 for everyone
# (the method is refused before any lookup, so nothing is read or changed).
DETAIL_METHODS = {r: {"patch", "delete"} for r in RULES} | {
    "conversations": {"patch"},
    "handoffs": {"patch"},
    "invitations": {"delete"},
    "audit-events": set(),
    "access-log": set(),
}

# Custom actions on detail routes: (resource, path, method, roles allowed).
ACTIONS = [
    ("applications", "submit", "post", WRITERS),
    ("applications", "approve", "post", MANAGERS),
    ("applications", "lease", "post", WRITERS),
    ("leases", "sign", "post", WRITERS),
    ("conversations", "messages", "get", EVERYONE),
    ("conversations", "messages", "post", WRITERS),
    ("conversations", "suggest-reply", "post", WRITERS),
]


def build_world(org):
    """One object of every kind in ``org``, all visible to agents (unassigned)."""
    unit = UnitFactory(property__organization=org)
    prospect = ProspectFactory(organization=org, assigned_agent=None)
    conversation = ConversationFactory(prospect=prospect)
    application = crm.Application.objects.create(
        organization=org, prospect=prospect, unit=unit, status=crm.Application.Status.DRAFT
    )
    lease = crm.Lease.objects.create(
        organization=org,
        prospect=prospect,
        unit=unit,
        start_date=date(2030, 1, 1),
        end_date=date(2031, 1, 1),
        term_months=12,
        monthly_rent=Decimal("1500.00"),
    )
    target = MembershipFactory(organization=org, role=Membership.Role.LEASING_AGENT)
    invitation = Invitation.objects.create(
        organization=org,
        email=f"invitee-{org.pk}@example.com",
        role="LEASING_AGENT",
        token_hash=f"{org.pk:064d}",
        expires_at=timezone.now() + timedelta(days=1),
    )
    return {
        "properties": unit.property,
        "units": unit,
        "policies": PropertyPolicyFactory(organization=org),
        "prospects": prospect,
        "tours": TourFactory(prospect=prospect, unit=unit, agent=None),
        "conversations": conversation,
        "applications": application,
        "leases": lease,
        "renewals": crm.Renewal.objects.create(
            organization=org,
            lease=lease,
            offered_rent=Decimal("1550.00"),
            term_months=12,
            offer_expires_on=date(2030, 12, 1),
        ),
        "handoffs": crm.HandoffTask.objects.create(
            organization=org,
            conversation=conversation,
            prospect=prospect,
            reason=crm.HandoffTask.Reason.OUT_OF_SCOPE,
            question="Can I sublet?",
        ),
        "memberships": target,
        "invitations": invitation,
        "audit-events": AuditEvent.objects.create(
            organization=org, action="create", object_type="crm.prospect"
        ),
        "access-log": AccessChange.objects.create(
            organization=org, action="role_changed", target_email="x@example.com"
        ),
    }


@pytest.fixture
def world(org):
    return build_world(org)


@pytest.fixture
def client_as(api_for, org):
    def make(role):
        return api_for(MembershipFactory(organization=org, role=role).user)

    return make


def denied(resp) -> bool:
    return resp.status_code == 403


# --- the role table itself ---


def test_capability_table_is_exactly_what_the_product_promises():
    assert {role: capabilities_for(role) for role in ROLES} == {
        "OWNER": sorted(CAPABILITIES),
        "PROPERTY_MANAGER": [
            "applications.approve",
            "audit.view",
            "inventory.read",
            "inventory.write",
            "records.all",
            "records.read",
            "records.write",
            "team.view",
        ],
        "LEASING_AGENT": ["inventory.read", "records.read", "records.write"],
        "READ_ONLY": ["inventory.read", "records.all", "records.read"],
    }


def test_unknown_capability_fails_closed():
    from apps.accounts.roles import has_capability

    with pytest.raises(ValueError):
        has_capability("OWNER", "records.delete_everything")


# --- list routes ---


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize("resource", sorted(RULES))
def test_list_read(client_as, world, role, resource):
    readers, _ = RULES[resource]
    resp = client_as(role).get(f"/api/{resource}/")
    assert resp.status_code == (200 if role in readers else 403), resp.data


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize("resource", sorted(RULES))
def test_list_write(client_as, world, role, resource):
    _, writers = RULES[resource]
    resp = client_as(role).post(f"/api/{resource}/", {}, format="json")
    if role in writers:
        # Let through: 400 for the empty payload, 201 where every field is optional.
        assert resp.status_code in (201, 400, 405), resp.data
    else:
        assert denied(resp) or (not writers and resp.status_code == 405), resp.status_code


# --- detail routes (object permissions run after the tenant-scoped lookup) ---


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize("resource", sorted(RULES))
def test_detail_read(client_as, world, role, resource):
    readers, _ = RULES[resource]
    resp = client_as(role).get(f"/api/{resource}/{world[resource].pk}/")
    assert resp.status_code == (200 if role in readers else 403), resp.data


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize("resource", sorted(RULES))
def check_detail_write(client, world, role, resource, method):
    _, writers = RULES[resource]
    url = f"/api/{resource}/{world[resource].pk}/"
    resp = client.patch(url, {}, format="json") if method == "patch" else client.delete(url)
    if method not in DETAIL_METHODS[resource]:
        assert resp.status_code == 405
    elif role in writers:
        # 409: the row is still referenced (e.g. a prospect with a lease) and is kept.
        assert resp.status_code in (200, 204, 409), resp.data
    else:
        assert denied(resp), resp.status_code


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize("resource", sorted(RULES))
def test_detail_update(client_as, world, role, resource):
    check_detail_write(client_as(role), world, role, resource, "patch")


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize("resource", sorted(RULES))
def test_detail_delete(client_as, world, role, resource):
    check_detail_write(client_as(role), world, role, resource, "delete")


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize(
    "resource,action,method,allowed", ACTIONS, ids=[f"{a[0]}-{a[1]}-{a[2]}" for a in ACTIONS]
)
def test_detail_actions(client_as, world, role, resource, action, method, allowed):
    url = f"/api/{resource}/{world[resource].pk}/{action}/"
    resp = getattr(client_as(role), method)(url, {}, format="json")
    if role in allowed:
        assert not denied(resp), resp.data
    else:
        assert denied(resp), resp.status_code


def test_read_only_member_changes_nothing(client_as, world):
    client = client_as("READ_ONLY")
    before = {k: type(v).objects.count() for k, v in world.items()}
    prospect = world["prospects"]
    client.patch(f"/api/prospects/{prospect.pk}/", {"notes": "edited"}, format="json")
    client.post(
        f"/api/conversations/{world['conversations'].pk}/messages/", {"body": "hi"}, format="json"
    )
    client.post(f"/api/applications/{world['applications'].pk}/submit/")
    client.post(f"/api/leases/{world['leases'].pk}/sign/")
    prospect.refresh_from_db()
    assert prospect.notes == ""
    assert not crm.Message.objects.exists()
    assert world["applications"].__class__.objects.get().status == "DRAFT"
    assert world["leases"].__class__.objects.get().status == "DRAFT"
    assert {k: type(v).objects.count() for k, v in world.items()} == before


def test_read_only_sees_the_whole_org_unlike_agents(client_as, org, world):
    from .factories import UserFactory

    ProspectFactory(organization=org, assigned_agent=UserFactory())
    assert client_as("READ_ONLY").get("/api/prospects/").data["count"] == 2
    assert client_as("LEASING_AGENT").get("/api/prospects/").data["count"] == 1


# --- cross-tenant access: always 404, whatever the role in the caller's own org ---


@pytest.fixture
def foreign_world(other_org):
    return build_world(other_org)


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize("resource", sorted(RULES))
def test_cross_tenant_detail_is_404_for_every_role(client_as, world, foreign_world, role, resource):
    client = client_as(role)
    url = f"/api/{resource}/{foreign_world[resource].pk}/"
    assert client.get(url).status_code == 404
    assert client.patch(url, {}, format="json").status_code in (404, 405)
    assert client.delete(url).status_code in (404, 405)
    # Read-only endpoints answer 405 to writes before any lookup; nothing leaks either way.
    assert type(foreign_world[resource]).objects.filter(pk=foreign_world[resource].pk).exists()


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize(
    "resource,action,method,allowed", ACTIONS, ids=[f"{a[0]}-{a[1]}-{a[2]}" for a in ACTIONS]
)
def test_cross_tenant_actions_are_404(
    client_as, world, foreign_world, role, resource, action, method, allowed
):
    url = f"/api/{resource}/{foreign_world[resource].pk}/{action}/"
    assert getattr(client_as(role), method)(url, {}, format="json").status_code == 404


@pytest.mark.parametrize("resource", sorted(RULES))
def test_cross_tenant_rows_never_appear_in_lists(client_as, world, foreign_world, resource):
    params = {"status": "all"} if resource == "invitations" else {}
    resp = client_as("OWNER").get(f"/api/{resource}/", params)
    ids = {row["id"] for row in resp.data["results"]}
    assert world[resource].pk in ids
    assert foreign_world[resource].pk not in ids


def test_owner_cannot_change_or_remove_another_orgs_members(client_as, foreign_world):
    owner = client_as("OWNER")
    target = foreign_world["memberships"]
    url = f"/api/memberships/{target.pk}/"
    assert owner.patch(url, {"role": "OWNER"}, format="json").status_code == 404
    assert owner.delete(url).status_code == 404
    target.refresh_from_db()
    assert target.role == "LEASING_AGENT"
    assert (
        not AccessChange.objects.filter(organization=target.organization_id)
        .exclude(pk=foreign_world["access-log"].pk)
        .exists()
    )


def test_owner_cannot_revoke_another_orgs_invite(client_as, foreign_world):
    inv = foreign_world["invitations"]
    assert client_as("OWNER").delete(f"/api/invitations/{inv.pk}/").status_code == 404
    inv.refresh_from_db()
    assert inv.status == "pending"


@pytest.mark.parametrize("role", ROLES)
def test_selecting_a_foreign_org_by_header_is_404(client_as, other_org, role):
    client = client_as(role)
    for resource in RULES:
        resp = client.get(f"/api/{resource}/", HTTP_X_ORGANIZATION=str(other_org.pk))
        assert resp.status_code == 404, resource


def test_owner_in_one_org_is_only_an_agent_in_another(api_for, org, other_org):
    """Roles are per organization: the header decides which one applies."""
    user = MembershipFactory(organization=org, role="OWNER").user
    MembershipFactory(user=user, organization=other_org, role="LEASING_AGENT")
    client = api_for(user)
    assert client.get("/api/access-log/", HTTP_X_ORGANIZATION=str(org.pk)).status_code == 200
    assert client.get("/api/access-log/", HTTP_X_ORGANIZATION=str(other_org.pk)).status_code == 403
    assert (
        client.post(
            "/api/invitations/",
            {"email": "x@example.com", "role": "OWNER"},
            format="json",
            HTTP_X_ORGANIZATION=str(other_org.pk),
        ).status_code
        == 403
    )


def test_an_owner_cannot_invite_into_another_org(client_as, other_org):
    resp = client_as("OWNER").post(
        "/api/invitations/",
        {"email": "x@example.com", "role": "OWNER", "organization": other_org.pk},
        format="json",
    )
    assert resp.status_code == 201
    assert Invitation.objects.get(email="x@example.com").organization != other_org


def test_accepting_an_invite_joins_only_the_inviting_org(api_for, org, other_org):
    from rest_framework.test import APIClient

    from apps.accounts.services import hash_token

    Invitation.objects.create(
        organization=org,
        email="joiner@example.com",
        role="OWNER",
        token_hash=hash_token("tok"),
        expires_at=timezone.now() + timedelta(days=1),
    )
    resp = APIClient().post(
        "/api/auth/invitations/tok/accept/",
        {"password": "a-long-new-passphrase", "organization": other_org.pk},
        format="json",
    )
    assert resp.status_code == 201
    assert list(
        Membership.objects.filter(user__email="joiner@example.com").values_list(
            "organization_id", flat=True
        )
    ) == [org.pk]


# --- every API route is covered by the role system or is deliberately public ---

PUBLIC_OR_SELF = {
    # Authentication itself, and endpoints that act only on the caller's own account.
    "LoginView",
    "RefreshView",
    "LogoutView",
    "OIDCConfigView",
    "OIDCLoginView",
    "OIDCCallbackView",
    "InvitePreviewView",
    "AcceptInviteView",
    # Signed webhooks and the anonymous renter chat widget.
    "SendGridInboundView",
    "TwilioInboundView",
    "ChatView",
    # DRF's API root listing.
    "APIRootView",
}


def _api_views():
    def walk(patterns, prefix=""):
        for p in patterns:
            if isinstance(p, URLResolver):
                yield from walk(p.url_patterns, prefix + str(p.pattern))
            elif isinstance(p, URLPattern):
                yield prefix + str(p.pattern), p.callback

    for route, callback in walk(get_resolver().url_patterns):
        if route.startswith("api/") and not route.startswith(("api/schema", "api/docs")):
            yield route, callback


def test_every_org_scoped_route_enforces_roles():
    from apps.core.permissions import OrgRolePermission

    checked = 0
    for route, callback in _api_views():
        cls = getattr(callback, "cls", None)
        if cls is None or cls.__name__ in PUBLIC_OR_SELF:
            continue
        if route == "api/auth/me/":  # IsAuthenticated: returns only the caller's own profile
            continue
        perms = list(cls.permission_classes)
        actions = getattr(callback, "actions", None) or {}
        for name in set(actions.values()):
            extra = getattr(getattr(cls, name, None), "kwargs", {}).get("permission_classes")
            perms += list(extra or [])
        assert perms, route
        for perm in perms:
            assert issubclass(perm, OrgRolePermission), f"{route} has no role check ({perm})"
        checked += 1
    assert checked >= 28  # list + detail routes of 14 resources, plus actions
