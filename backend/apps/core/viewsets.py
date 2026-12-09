from django.db import transaction
from django.db.models import ProtectedError, QuerySet
from rest_framework import status, viewsets
from rest_framework.exceptions import APIException

from apps.core.permissions import OrgRolePermission
from apps.core.tenancy import resolve_membership


class Conflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "Other records still refer to this one, so it can't be deleted."
    default_code = "protected"


class OrgScopedViewSetMixin:
    """Restricts every queryset to the caller's organization.

    Objects outside the org are simply absent from the queryset, so detail
    routes return 404 rather than 403 and never leak existence.
    Writes need ``write_capability`` and reads ``read_capability`` (see
    ``apps.accounts.roles``). Roles without ``records.all`` (agents) get the narrowing
    subclasses define in ``scope_for_agent``.
    """

    permission_classes = [OrgRolePermission]

    @property
    def membership(self):
        return resolve_membership(self.request)

    @property
    def organization(self):
        return self.membership.organization

    def get_queryset(self) -> QuerySet:
        qs = super().get_queryset().filter(organization=self.organization)
        if not self.membership.sees_all_records:
            qs = self.scope_for_agent(qs)
        return qs

    def scope_for_agent(self, qs: QuerySet) -> QuerySet:
        return qs

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        if self.request and self.request.user.is_authenticated:
            ctx["organization"] = self.organization
            ctx["membership"] = self.membership
        return ctx

    def perform_create(self, serializer):
        serializer.save(organization=self.organization)

    def perform_destroy(self, instance):
        # A row still referenced through a PROTECT foreign key (a prospect or unit with a
        # lease) used to surface as a 500; answer 409 and keep it.
        try:
            with transaction.atomic():
                super().perform_destroy(instance)
        except ProtectedError:
            raise Conflict() from None


class OrgScopedModelViewSet(OrgScopedViewSetMixin, viewsets.ModelViewSet):
    pass
