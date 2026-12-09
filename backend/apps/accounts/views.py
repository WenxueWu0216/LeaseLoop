from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import (
    APIException,
    AuthenticationFailed,
    NotFound,
    PermissionDenied,
)
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.audit.services import record_login
from apps.core.permissions import OrgRolePermission, require
from apps.core.throttling import AnonThrottle, LoginIPThrottle
from apps.core.viewsets import OrgScopedViewSetMixin

from . import services
from .auth import AuthView, set_refresh_cookie
from .models import Invitation, Membership, User
from .serializers import (
    AcceptInviteResponse,
    AcceptInviteSerializer,
    InvitationSerializer,
    InvitePreviewSerializer,
    MembershipSerializer,
    MeSerializer,
    OrganizationSerializer,
)
from .tokens import VersionedJWTAuthentication, issue_tokens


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
    mixins.UpdateModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """The org's members. PATCH changes a role; DELETE deprovisions the member.

    New members join through invites (``/api/invitations/``).
    """

    queryset = Membership.objects.select_related("user").order_by("id")
    serializer_class = MembershipSerializer
    permission_classes = [TeamPermission]

    def perform_update(self, serializer):
        new_role = serializer.validated_data.get("role", serializer.instance.role)
        serializer.instance = services.change_role(self.request, serializer.instance, new_role)

    def perform_destroy(self, instance):
        services.remove_member(self.request, instance)


class InvitationViewSet(
    OrgScopedViewSetMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """Owners invite people by email with a role. DELETE revokes a pending invite."""

    queryset = Invitation.objects.select_related("invited_by").order_by("-created_at", "-id")
    serializer_class = InvitationSerializer
    permission_classes = [require("team.manage")]

    @extend_schema(
        parameters=[
            OpenApiParameter("status", str, enum=["pending", "all"], description="Default pending")
        ]
    )
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action == "list" and self.request.query_params.get("status", "pending") != "all":
            qs = qs.pending()
        return qs

    def perform_create(self, serializer):
        serializer.instance = services.create_invitation(
            self.request,
            self.organization,
            serializer.validated_data["email"],
            serializer.validated_data["role"],
        )

    def perform_destroy(self, instance):
        services.revoke_invitation(self.request, instance)


class Gone(APIException):
    status_code = status.HTTP_410_GONE
    default_code = "gone"


class InviteTokenView(AuthView):
    """Public endpoints addressed by the invite token from the email link."""

    def get_invitation(self, token: str) -> Invitation:
        invitation = (
            Invitation.objects.select_related("organization")
            .filter(token_hash=services.hash_token(token))
            .first()
        )
        if invitation is None:
            raise NotFound("Invite not found.")
        return invitation


class InvitePreviewView(InviteTokenView):
    """GET what an invite offers, so the accept page can show it."""

    throttle_classes = [AnonThrottle]

    @extend_schema(responses=InvitePreviewSerializer)
    def get(self, request, token: str):
        inv = self.get_invitation(token)
        data = {
            "organization": inv.organization.name,
            "email": inv.email,
            "role": inv.role,
            "role_label": Membership.Role(inv.role).label,
            "status": inv.status,
            "expires_at": inv.expires_at,
            "account_exists": User.objects.filter(email__iexact=inv.email).exists(),
        }
        return Response(InvitePreviewSerializer(data).data)


class AcceptInviteView(InviteTokenView):
    """POST to accept an invite.

    - Signed in (Bearer token, e.g. after SSO): the account's email must match the invite.
    - Not signed in, no account for that email yet: creates one with the given password.
    - Not signed in, account exists: the account's password is required.

    An expired, revoked or used invite answers 410 Gone.
    """

    authentication_classes = [VersionedJWTAuthentication]
    # Password guesses go through the same per-IP budget as the login form.
    throttle_classes = [LoginIPThrottle]

    @extend_schema(request=AcceptInviteSerializer, responses=AcceptInviteResponse)
    def post(self, request, token: str):
        inv = self.get_invitation(token)
        if inv.status != "pending":
            raise Gone(f"This invite is {inv.status}.")
        body = AcceptInviteSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        data = body.validated_data
        signed_in = request.user and request.user.is_authenticated
        new_session = False

        with transaction.atomic():
            if signed_in:
                user = request.user
                if user.email.lower() != inv.email.lower():
                    raise PermissionDenied("You are signed in as a different email address.")
            else:
                user = User.objects.filter(email__iexact=inv.email).first()
                password = data.get("password") or ""
                if user is not None:
                    if not (user.is_active and user.check_password(password)):
                        record_login(request, success=False, email=inv.email)
                        raise AuthenticationFailed("Wrong password for this account.")
                else:
                    candidate = User(
                        email=inv.email,
                        first_name=data.get("first_name", ""),
                        last_name=data.get("last_name", ""),
                    )
                    try:
                        validate_password(password, candidate)
                    except DjangoValidationError as exc:
                        raise serializers.ValidationError({"password": exc.messages}) from None
                    user = User.objects.create_user(
                        email=inv.email,
                        password=password,
                        first_name=data.get("first_name", ""),
                        last_name=data.get("last_name", ""),
                    )
                new_session = True
            try:
                membership = services.accept_invitation(request, inv.pk, user)
            except services.InviteUnavailable as exc:  # lost a race; rolls back the account
                raise Gone(f"This invite is {exc.status}.") from None

        access = None
        refresh = None
        if new_session:
            record_login(request, success=True, email=user.email, user=user)
            access, refresh = issue_tokens(user)
        response = Response(
            {
                "organization": OrganizationSerializer(membership.organization).data,
                "role": membership.role,
                "access": access,
            },
            status=status.HTTP_201_CREATED,
        )
        if refresh:
            set_refresh_cookie(response, refresh)
        return response
