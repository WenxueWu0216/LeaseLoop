from drf_spectacular.utils import extend_schema
from rest_framework import mixins, viewsets
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.core.permissions import OrgRolePermission
from apps.core.viewsets import OrgScopedViewSetMixin

from .models import Membership
from .serializers import MembershipSerializer, MeSerializer


@extend_schema(responses=MeSerializer)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def me(request):
    return Response(MeSerializer(request.user).data)


class TeamPermission(OrgRolePermission):
    """Owners and managers see the team; only owners change it."""

    default_read = "team.view"
    default_write = "team.manage"


class MembershipViewSet(
    OrgScopedViewSetMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """Team management: owners change it, managers can see it."""

    queryset = Membership.objects.select_related("user").order_by("id")
    serializer_class = MembershipSerializer
    permission_classes = [TeamPermission]
