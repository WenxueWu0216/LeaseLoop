from rest_framework import serializers

from .models import AccessChange, AuditEvent


class AuditEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = AuditEvent
        fields = [
            "id",
            "timestamp",
            "action",
            "actor",
            "actor_email",
            "object_type",
            "object_id",
            "changes",
            "ip",
        ]
        read_only_fields = fields


class AccessChangeSerializer(serializers.ModelSerializer):
    class Meta:
        model = AccessChange
        fields = [
            "id",
            "timestamp",
            "action",
            "actor",
            "actor_email",
            "target_user",
            "target_email",
            "from_role",
            "to_role",
            "ip",
        ]
        read_only_fields = fields
