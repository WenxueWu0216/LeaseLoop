from django.contrib import admin

from .models import AccessChange, AuditEvent


@admin.register(AuditEvent)
class AuditEventAdmin(admin.ModelAdmin):
    list_display = (
        "timestamp",
        "organization",
        "actor_email",
        "action",
        "object_type",
        "object_id",
    )
    list_filter = ("action", "object_type")
    search_fields = ("actor_email", "object_id")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(AccessChange)
class AccessChangeAdmin(admin.ModelAdmin):
    list_display = (
        "timestamp",
        "organization",
        "actor_email",
        "action",
        "target_email",
        "from_role",
        "to_role",
    )
    list_filter = ("action",)
    search_fields = ("actor_email", "target_email")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
