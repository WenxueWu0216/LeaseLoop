from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models
from django.utils.crypto import salted_hmac
from django.utils.text import slugify

from apps.core.models import TimeStampedModel


class Organization(TimeStampedModel):
    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=80, unique=True)

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)[:80]
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.name


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(self, email, password, **extra):
        if not email:
            raise ValueError("Email is required")
        user = self.model(email=self.normalize_email(email), **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra):
        extra.setdefault("is_staff", False)
        extra.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra)

    def create_superuser(self, email, password=None, **extra):
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        return self._create_user(email, password, **extra)


class User(AbstractUser):
    username = None
    email = models.EmailField(unique=True)
    phone = models.CharField(max_length=32, blank=True)
    # Bumped to revoke every credential the user holds: access tokens carry it as the
    # "ver" claim and the session hash mixes it in, so either stops working at once.
    token_version = models.PositiveIntegerField(default=0)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS: list[str] = []

    objects = UserManager()

    def __str__(self) -> str:
        return self.get_full_name() or self.email

    def _get_session_auth_hash(self, secret=None):
        key_salt = "leaseloop.accounts.User.session_auth_hash"
        return salted_hmac(
            key_salt, f"{self.password}:{self.token_version}", secret=secret, algorithm="sha256"
        ).hexdigest()


class Membership(TimeStampedModel):
    # Stored values of the two original roles are kept so existing rows and tokens stay
    # valid; the labels are what people see.
    class Role(models.TextChoices):
        OWNER = "OWNER", "Owner"
        PROPERTY_MANAGER = "PROPERTY_MANAGER", "Manager"
        LEASING_AGENT = "LEASING_AGENT", "Agent"
        READ_ONLY = "READ_ONLY", "Read-only"

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="memberships")
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="memberships"
    )
    role = models.CharField(max_length=32, choices=Role.choices, default=Role.LEASING_AGENT)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "organization"], name="uniq_membership"),
        ]

    def can(self, capability: str) -> bool:
        from .roles import has_capability

        return has_capability(self.role, capability)

    @property
    def is_owner(self) -> bool:
        return self.role == self.Role.OWNER

    @property
    def is_manager(self) -> bool:
        """Manager-level: runs the whole org (owners included)."""
        return self.role in (self.Role.OWNER, self.Role.PROPERTY_MANAGER)

    @property
    def sees_all_records(self) -> bool:
        """False for agents, whose lists are narrowed to their own and unassigned work."""
        return self.can("records.all")

    def __str__(self) -> str:
        return f"{self.user} @ {self.organization} ({self.role})"


class InvitationQuerySet(models.QuerySet):
    def pending(self):
        from django.utils import timezone

        return self.filter(
            accepted_at__isnull=True, revoked_at__isnull=True, expires_at__gt=timezone.now()
        )


class Invitation(TimeStampedModel):
    """An owner's offer of a role in their org to an email address.

    Only a SHA-256 of the token is stored; the token itself exists only in the emailed
    link, so a database leak exposes no usable invite. Invites are single-use and expire.
    """

    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="invitations"
    )
    email = models.EmailField()
    role = models.CharField(max_length=32, choices=Membership.Role.choices)
    token_hash = models.CharField(max_length=64, unique=True)
    invited_by = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name="+")
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)
    accepted_by = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    revoked_at = models.DateTimeField(null=True, blank=True)

    objects = InvitationQuerySet.as_manager()

    class Meta:
        indexes = [models.Index(fields=["organization", "email"], name="invite_org_email")]

    @property
    def status(self) -> str:
        from django.utils import timezone

        if self.accepted_at:
            return "accepted"
        if self.revoked_at:
            return "revoked"
        if self.expires_at <= timezone.now():
            return "expired"
        return "pending"

    def __str__(self) -> str:
        return f"{self.email} -> {self.organization} ({self.role}, {self.status})"


class ExternalIdentity(TimeStampedModel):
    """Links an OpenID Connect subject (issuer + sub) to a local user."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="external_identities")
    issuer = models.CharField(max_length=255)
    subject = models.CharField(max_length=255)
    last_login_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["issuer", "subject"], name="uniq_external_identity"),
        ]

    def __str__(self) -> str:
        return f"{self.user} via {self.issuer}"
