"""Provisioning and deprovisioning: invites, role changes, removals.

Every change to someone's access writes an ``AccessChange`` row in the same
transaction, so the access log holds a row exactly when the change committed.
"""

import hashlib
import secrets
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.audit.models import AccessChange
from apps.audit.services import record_access_change

from .models import Invitation, Membership, Organization, User
from .tokens import revoke_all_credentials

Role = Membership.Role


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def invite_url(token: str) -> str:
    return f"{settings.FRONTEND_URL.rstrip('/')}/invite/{token}"


def _owner_count(org_id: int, *, lock: bool = False) -> int:
    qs = Membership.objects.filter(organization_id=org_id, role=Role.OWNER)
    if lock:
        # Lock the owners' rows so two owners demoting each other at once can't both pass.
        return len(list(qs.select_for_update()))
    return qs.count()


def create_invitation(request, org: Organization, email: str, role: str) -> Invitation:
    email = email.strip().lower()
    if Membership.objects.filter(organization=org, user__email__iexact=email).exists():
        raise ValidationError({"email": "This person is already a member."})
    if Invitation.objects.pending().filter(organization=org, email__iexact=email).exists():
        raise ValidationError({"email": "This person already has a pending invite."})
    token = secrets.token_urlsafe(32)
    with transaction.atomic():
        invitation = Invitation.objects.create(
            organization=org,
            email=email,
            role=role,
            token_hash=hash_token(token),
            invited_by=request.user,
            expires_at=timezone.now() + timedelta(hours=settings.INVITE_TTL_HOURS),
        )
        record_access_change(
            request,
            organization_id=org.pk,
            action=AccessChange.Action.INVITE_SENT,
            target_email=email,
            target_user=User.objects.filter(email__iexact=email).first(),
            to_role=role,
        )
        # Sent after commit: a rolled-back invite must not reach anyone's inbox.
        transaction.on_commit(lambda: _send_invite_email(invitation, token, request.user))
    return invitation


def _send_invite_email(invitation: Invitation, token: str, inviter: User) -> None:
    role = Role(invitation.role).label
    send_mail(
        subject=f"You're invited to {invitation.organization.name} on LeaseLoop",
        message=(
            f"{inviter.get_full_name() or inviter.email} invited you to join "
            f"{invitation.organization.name} as {role}.\n\n"
            f"Accept the invite: {invite_url(token)}\n\n"
            f"The link expires on {invitation.expires_at:%Y-%m-%d %H:%M} UTC and works once."
        ),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[invitation.email],
    )


def revoke_invitation(request, invitation: Invitation) -> None:
    with transaction.atomic():
        invitation = Invitation.objects.select_for_update().get(pk=invitation.pk)
        if invitation.status != "pending":
            raise ValidationError({"status": f"This invite is already {invitation.status}."})
        invitation.revoked_at = timezone.now()
        invitation.save(update_fields=["revoked_at", "updated_at"])
        record_access_change(
            request,
            organization_id=invitation.organization_id,
            action=AccessChange.Action.INVITE_REVOKED,
            target_email=invitation.email,
            from_role=invitation.role,
        )


class InviteUnavailable(Exception):
    def __init__(self, status: str):
        self.status = status
        super().__init__(status)


def accept_invitation(request, invitation_id: int, user: User) -> Membership:
    """Turn a pending invite into a membership for ``user`` (whose email must match).

    Locks the invite row so a token raced from two tabs is used once.
    """
    with transaction.atomic():
        invitation = (Invitation.objects.select_for_update().select_related("organization")).get(
            pk=invitation_id
        )
        if invitation.status != "pending":
            raise InviteUnavailable(invitation.status)
        if user.email.lower() != invitation.email.lower():
            raise ValidationError({"email": "This invite was sent to a different email address."})
        try:
            with transaction.atomic():
                membership = Membership.objects.create(
                    user=user, organization=invitation.organization, role=invitation.role
                )
        except IntegrityError:
            raise ValidationError({"email": "You are already a member."}) from None
        invitation.accepted_at = timezone.now()
        invitation.accepted_by = user
        invitation.save(update_fields=["accepted_at", "accepted_by", "updated_at"])
        record_access_change(
            request,
            organization_id=invitation.organization_id,
            action=AccessChange.Action.INVITE_ACCEPTED,
            target_email=user.email,
            target_user=user,
            to_role=invitation.role,
            actor=user,
        )
    return membership


def change_role(request, membership: Membership, new_role: str) -> Membership:
    with transaction.atomic():
        membership = Membership.objects.select_for_update().get(pk=membership.pk)
        old_role = membership.role
        if old_role == new_role:
            return membership
        if old_role == Role.OWNER and _owner_count(membership.organization_id, lock=True) <= 1:
            raise ValidationError({"role": "An organization needs at least one owner."})
        membership.role = new_role
        membership.save(update_fields=["role", "updated_at"])
        record_access_change(
            request,
            organization_id=membership.organization_id,
            action=AccessChange.Action.ROLE_CHANGED,
            target_email=membership.user.email,
            target_user=membership.user,
            from_role=old_role,
            to_role=new_role,
        )
    # A role is read from the database on every request, so the change applies to the
    # very next call; existing tokens need no revocation.
    return membership


def remove_member(request, membership: Membership) -> None:
    """Deprovision: drop the membership and sign the user out everywhere, at once."""
    user = membership.user
    with transaction.atomic():
        membership = Membership.objects.select_for_update().get(pk=membership.pk)
        if (
            membership.role == Role.OWNER
            and _owner_count(membership.organization_id, lock=True) <= 1
        ):
            raise ValidationError({"role": "An organization needs at least one owner."})
        record_access_change(
            request,
            organization_id=membership.organization_id,
            action=AccessChange.Action.MEMBER_REMOVED,
            target_email=user.email,
            target_user=user,
            from_role=membership.role,
        )
        membership.delete()
        revoke_all_credentials(user)
