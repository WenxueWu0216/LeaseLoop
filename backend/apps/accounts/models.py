from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models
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

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS: list[str] = []

    objects = UserManager()

    def __str__(self) -> str:
        return self.get_full_name() or self.email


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
