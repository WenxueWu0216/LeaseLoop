"""Who may do what inside an organization.

One table is the single source of truth: the DRF permission classes check it on every
request, and ``/api/auth/me/`` sends each membership's capabilities to the browser so
the UI hides what the API would refuse.
"""

from .models import Membership

Role = Membership.Role

OWNER = Role.OWNER
MANAGER = Role.PROPERTY_MANAGER
AGENT = Role.LEASING_AGENT
READ_ONLY = Role.READ_ONLY
ALL_ROLES = frozenset(Role.values)

CAPABILITIES: dict[str, frozenset[str]] = {
    # Prospects, tours, conversations, applications, leases, renewals, handoffs.
    "records.read": ALL_ROLES,
    "records.write": frozenset({OWNER, MANAGER, AGENT}),
    # See every record in the org; without it (agents) lists are narrowed to own work.
    "records.all": frozenset({OWNER, MANAGER, READ_ONLY}),
    "applications.approve": frozenset({OWNER, MANAGER}),
    # Properties, units and policies.
    "inventory.read": ALL_ROLES,
    "inventory.write": frozenset({OWNER, MANAGER}),
    "team.view": frozenset({OWNER, MANAGER}),
    "team.manage": frozenset({OWNER}),
    "audit.view": frozenset({OWNER, MANAGER}),
    "access_log.view": frozenset({OWNER}),
}


def has_capability(role: str, capability: str) -> bool:
    try:
        return role in CAPABILITIES[capability]
    except KeyError:
        # A typo in a view must fail closed, loudly.
        raise ValueError(f"Unknown capability {capability!r}") from None


def capabilities_for(role: str) -> list[str]:
    return sorted(cap for cap, roles in CAPABILITIES.items() if role in roles)
