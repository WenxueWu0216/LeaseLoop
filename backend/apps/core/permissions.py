"""Role-based authorization, enforced per organization.

Every org-scoped view uses ``OrgRolePermission`` (directly or via
``OrgScopedViewSetMixin``). A view declares which capability reads need and which
writes need; the role -> capability table lives in ``apps.accounts.roles``.

On detail routes the role check runs against the looked-up object, so an id from
another tenant yields 404 (it is absent from the scoped queryset) rather than 403,
whatever the caller's role. Every detail route must therefore call ``get_object()``;
``tests/test_permissions_matrix.py`` checks each one.
"""

from rest_framework.permissions import SAFE_METHODS, BasePermission

from apps.core.tenancy import resolve_membership


class IsOrgMember(BasePermission):
    """Signed in and a member of the selected organization (any role)."""

    def has_permission(self, request, view) -> bool:
        if not (request.user and request.user.is_authenticated):
            return False
        resolve_membership(request)
        return True


class OrgRolePermission(IsOrgMember):
    """Reads need ``view.read_capability``; writes need ``view.write_capability``."""

    default_read = "records.read"
    default_write = "records.write"
    message = "Your role does not allow this action."

    def capability_for(self, request, view) -> str:
        if request.method in SAFE_METHODS:
            return getattr(view, "read_capability", self.default_read)
        return getattr(view, "write_capability", self.default_write)

    def _allowed(self, request, view) -> bool:
        return resolve_membership(request).can(self.capability_for(request, view))

    def has_permission(self, request, view) -> bool:
        if not super().has_permission(request, view):
            return False
        lookup = getattr(view, "lookup_url_kwarg", None) or getattr(view, "lookup_field", None)
        if lookup and view.kwargs.get(lookup):
            return True  # decided in has_object_permission, after the tenant lookup
        return self._allowed(request, view)

    def has_object_permission(self, request, view, obj) -> bool:
        return self._allowed(request, view)


def require(capability: str) -> type[BasePermission]:
    """A permission class that needs ``capability`` for every method.

    Used for actions stricter than their viewset (approving an application) and for
    resources that are entirely privileged (team, audit trail).
    """

    class RequireCapability(OrgRolePermission):
        message = f"Your role does not allow this action ({capability})."

        def capability_for(self, request, view) -> str:
            return capability

    RequireCapability.__name__ = RequireCapability.__qualname__ = f"Require[{capability}]"
    RequireCapability.capability = capability
    return RequireCapability


class InventoryPermission(OrgRolePermission):
    """Properties, units, policies: everyone reads, owners and managers write."""

    default_read = "inventory.read"
    default_write = "inventory.write"
