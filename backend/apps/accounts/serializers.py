from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from .models import Invitation, Membership, Organization, User
from .roles import capabilities_for


class OrganizationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Organization
        fields = ["id", "name", "slug"]


class UserSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "email", "first_name", "last_name"]


class MembershipSerializer(serializers.ModelSerializer):
    """Team member. Only the role is writable; people join through invites."""

    user = UserSummarySerializer(read_only=True)
    role_label = serializers.CharField(source="get_role_display", read_only=True)

    class Meta:
        model = Membership
        fields = ["id", "user", "role", "role_label", "created_at"]
        read_only_fields = ["created_at"]


class InvitationSerializer(serializers.ModelSerializer):
    invited_by = UserSummarySerializer(read_only=True)
    status = serializers.CharField(read_only=True)

    class Meta:
        model = Invitation
        fields = ["id", "email", "role", "status", "invited_by", "created_at", "expires_at"]
        read_only_fields = ["created_at", "expires_at"]


class InvitePreviewSerializer(serializers.Serializer):
    organization = serializers.CharField()
    email = serializers.EmailField()
    role = serializers.CharField()
    role_label = serializers.CharField()
    status = serializers.CharField()
    expires_at = serializers.DateTimeField()
    account_exists = serializers.BooleanField()


class AcceptInviteSerializer(serializers.Serializer):
    password = serializers.CharField(required=False, allow_blank=True, trim_whitespace=False)
    first_name = serializers.CharField(required=False, allow_blank=True, max_length=150)
    last_name = serializers.CharField(required=False, allow_blank=True, max_length=150)


class AcceptInviteResponse(serializers.Serializer):
    organization = OrganizationSerializer()
    role = serializers.CharField()
    access = serializers.CharField(allow_null=True)


class MyMembershipSerializer(serializers.ModelSerializer):
    organization = OrganizationSerializer(read_only=True)
    role_label = serializers.CharField(source="get_role_display", read_only=True)
    capabilities = serializers.SerializerMethodField()

    class Meta:
        model = Membership
        fields = ["organization", "role", "role_label", "capabilities"]

    def get_capabilities(self, membership) -> list[str]:
        return capabilities_for(membership.role)


class MeSerializer(serializers.ModelSerializer):
    memberships = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "email", "first_name", "last_name", "memberships"]

    @extend_schema_field(MyMembershipSerializer(many=True))
    def get_memberships(self, user):
        qs = user.memberships.select_related("organization").order_by("id")
        return MyMembershipSerializer(qs, many=True).data
