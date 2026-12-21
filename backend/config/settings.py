import os
from datetime import timedelta
from pathlib import Path

from celery.schedules import crontab
from csp.constants import NONE, SELF
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def env_bool(name: str, default: bool = False) -> bool:
    return env(name, str(default)).lower() in {"1", "true", "yes", "on"}


DEV_SECRET_KEY = "dev-insecure-change-me"
SECRET_KEY = env("DJANGO_SECRET_KEY", DEV_SECRET_KEY)
DEBUG = env_bool("DJANGO_DEBUG", False)
# The key signs sessions, password-reset links and JWTs: a guessable one lets anyone
# forge a login. Refuse to run without a real one outside DEBUG.
if not DEBUG and (
    SECRET_KEY in {DEV_SECRET_KEY, "change-me"} or len(SECRET_KEY) < 50 or len(set(SECRET_KEY)) < 5
):
    raise ImproperlyConfigured(
        "DJANGO_SECRET_KEY must be a random value of at least 50 characters when DEBUG is off."
    )
ALLOWED_HOSTS = [h for h in env("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h]
CSRF_TRUSTED_ORIGINS = [o for o in env("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",") if o]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "django_filters",
    "corsheaders",
    "csp",
    "drf_spectacular",
    "apps.core",
    "apps.accounts",
    "apps.properties",
    "apps.crm",
    "apps.integrations",
    "apps.assistant",
    "apps.audit",
]

MIDDLEWARE = [
    "apps.core.middleware.RequestMetricsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "csp.middleware.CSPMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("POSTGRES_DB", "leaseloop"),
        "USER": env("POSTGRES_USER", "leaseloop"),
        "PASSWORD": env("POSTGRES_PASSWORD", "leaseloop"),
        "HOST": env("POSTGRES_HOST", "localhost"),
        "PORT": env("POSTGRES_PORT", "5432"),
        "CONN_MAX_AGE": int(env("POSTGRES_CONN_MAX_AGE", "60")),
    }
}

AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "apps.accounts.tokens.VersionedJWTAuthentication",
        # Sessions stay for the Django admin and the browsable Swagger UI.
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_FILTER_BACKENDS": [
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.OrderingFilter",
        "rest_framework.filters.SearchFilter",
    ],
    "DEFAULT_PAGINATION_CLASS": "apps.core.pagination.StandardPagination",
    "PAGE_SIZE": 25,
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_THROTTLE_CLASSES": [
        "apps.core.throttling.AnonThrottle",
        "apps.core.throttling.UserThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": env("THROTTLE_ANON_RATE", "60/min"),
        "user": env("THROTTLE_USER_RATE", "600/min"),
        "login_ip": env("THROTTLE_LOGIN_IP_RATE", "5/min"),
        "login_user": env("THROTTLE_LOGIN_USER_RATE", "5/min"),
        "refresh_ip": env("THROTTLE_REFRESH_IP_RATE", "30/min"),
        "assistant_chat": env("ASSISTANT_CHAT_RATE", "30/min"),
    },
    # Proxies in front of Django that append to X-Forwarded-For. 0 means use the TCP
    # peer address; set it to 1 behind a single load balancer.
    "NUM_PROXIES": int(env("NUM_PROXIES", "0")),
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=15),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
    "AUTH_HEADER_TYPES": ("Bearer",),
}
JWT_REFRESH_COOKIE = "ll_refresh"

# Where people open the app; invite links point here.
FRONTEND_URL = env("FRONTEND_URL", "http://localhost:5173")
INVITE_TTL_HOURS = int(env("INVITE_TTL_HOURS", "72"))
# Development prints email to the console; set EMAIL_BACKEND/EMAIL_HOST for real SMTP.
EMAIL_BACKEND = env("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = env("EMAIL_HOST", "localhost")
EMAIL_PORT = int(env("EMAIL_PORT", "25"))
# For django.core.mail.backends.filebased.EmailBackend (the end-to-end tests read invites here).
EMAIL_FILE_PATH = env("EMAIL_FILE_PATH", str(BASE_DIR / "tmp" / "mail"))
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", "LeaseLoop <no-reply@leaseloop.local>")

# OpenID Connect single sign-on (password login keeps working alongside it). The local
# Keycloak realm in keycloak/ matches the defaults below; for Google use
# https://accounts.google.com/.well-known/openid-configuration and your own client.
OIDC_ENABLED = env_bool("OIDC_ENABLED", False)
OIDC_PROVIDER_NAME = env("OIDC_PROVIDER_NAME", "Keycloak")
OIDC_DISCOVERY_URL = env(
    "OIDC_DISCOVERY_URL",
    "http://localhost:8080/realms/leaseloop/.well-known/openid-configuration",
)
OIDC_CLIENT_ID = env("OIDC_CLIENT_ID", "leaseloop")
OIDC_CLIENT_SECRET = env("OIDC_CLIENT_SECRET")
OIDC_SCOPES = env("OIDC_SCOPES", "openid email profile")
# Must be registered with the provider. It is on the app's own origin (the dev proxy
# forwards /api) so the refresh cookie set by the callback belongs to the app.
OIDC_REDIRECT_URI = (
    env("OIDC_REDIRECT_URI") or f"{FRONTEND_URL.rstrip('/')}/api/auth/oidc/callback/"
)
if OIDC_ENABLED and not OIDC_CLIENT_SECRET:
    raise ImproperlyConfigured("OIDC_ENABLED needs OIDC_CLIENT_SECRET.")
# Off only for plain-http local development.
JWT_REFRESH_COOKIE_SECURE = env_bool("JWT_REFRESH_COOKIE_SECURE", not DEBUG)

SPECTACULAR_SETTINGS = {
    "TITLE": "LeaseLoop API",
    # The schema maps every endpoint; only signed-in users (admin session or JWT) see it.
    "SERVE_PERMISSIONS": ["rest_framework.permissions.IsAuthenticated"],
    "DESCRIPTION": "Multi-tenant apartment leasing CRM",
    "VERSION": "0.1.0",
    "ENUM_NAME_OVERRIDES": {
        "ProspectStatusEnum": "apps.crm.models.Prospect.Status",
        "TourStatusEnum": "apps.crm.models.Tour.Status",
        "ApplicationStatusEnum": "apps.crm.models.Application.Status",
        "LeaseStatusEnum": "apps.crm.models.Lease.Status",
        "RenewalStatusEnum": "apps.crm.models.Renewal.Status",
        "HandoffStatusEnum": "apps.crm.models.HandoffTask.Status",
        "UnitStatusEnum": "apps.properties.models.Unit.Status",
    },
}

REDIS_URL = env("REDIS_URL", "redis://localhost:6379/0")
# Shared cache so rate-limit counters are global, not per gunicorn worker.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        # An empty CACHE_URL (as in .env.example) means "use REDIS_URL".
        "LOCATION": env("CACHE_URL") or REDIS_URL,
        "KEY_PREFIX": "leaseloop",
        "TIMEOUT": 300,
    }
}
CELERY_BROKER_URL = env("CELERY_BROKER_URL", REDIS_URL)
CELERY_RESULT_BACKEND = env("CELERY_RESULT_BACKEND", REDIS_URL)
CELERY_TASK_ALWAYS_EAGER = env_bool("CELERY_TASK_ALWAYS_EAGER", False)
CELERY_TASK_ACKS_LATE = True
CELERY_TIMEZONE = TIME_ZONE
CELERY_TASK_EAGER_PROPAGATES = True
CELERY_BEAT_SCHEDULE = {
    "tour-reminders": {
        "task": "apps.integrations.tasks.send_tour_reminders",
        "schedule": 300.0,
    },
    "stale-prospect-followups": {
        "task": "apps.integrations.tasks.follow_up_stale_prospects",
        "schedule": crontab(minute=7),
    },
    "ils-lead-sync": {
        "task": "apps.integrations.tasks.sync_all_lead_sources",
        "schedule": 900.0,
    },
}

# Webhooks and outbound messaging
TWILIO_AUTH_TOKEN = env("TWILIO_AUTH_TOKEN")
SENDGRID_INBOUND_TOKEN = env("SENDGRID_INBOUND_TOKEN")
# Public URL Twilio calls (signatures cover the exact URL); defaults to the request's own.
WEBHOOK_PUBLIC_BASE_URL = env("WEBHOOK_PUBLIC_BASE_URL")
OUTBOUND_BACKEND = env("OUTBOUND_BACKEND", "apps.integrations.outbound.LogBackend")
ILS_FEED_DIR = env("ILS_FEED_DIR", str(BASE_DIR / "apps" / "integrations" / "sample_payloads"))
FOLLOWUP_AFTER_DAYS = int(env("FOLLOWUP_AFTER_DAYS", "3"))
FOLLOWUP_MAX_AGE_DAYS = int(env("FOLLOWUP_MAX_AGE_DAYS", "30"))
FOLLOWUP_MAX = int(env("FOLLOWUP_MAX", "2"))
FOLLOWUP_BATCH = int(env("FOLLOWUP_BATCH", "500"))

ANTHROPIC_API_KEY = env("ANTHROPIC_API_KEY")
LLM_PROVIDER = env("LLM_PROVIDER", "mock")  # mock | anthropic
LLM_MODEL = env("LLM_MODEL", "claude-opus-5-5")
LLM_EFFORT = env("LLM_EFFORT", "medium")
# Below this cosine similarity, retrieval alone doesn't count as grounding (the answer
# then needs a tool result or it is handed off). 0.20 sits above every unanswerable
# question in evals/dev_questions.jsonl for the hashing embedder; see docs/assistant.md.
ASSISTANT_MIN_RETRIEVAL_SCORE = float(env("ASSISTANT_MIN_RETRIEVAL_SCORE", "0.20"))

# Requests slower than this, or with more queries than this, are logged at WARNING.
SLOW_REQUEST_MS = int(env("SLOW_REQUEST_MS", "500"))
MAX_QUERIES_PER_REQUEST = int(env("MAX_QUERIES_PER_REQUEST", "30"))

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"json": {"()": "apps.core.logging.JsonFormatter"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "json"}},
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", "INFO")},
    "loggers": {
        "leaseloop.request": {
            "handlers": ["console"],
            "level": env("REQUEST_LOG_LEVEL", "INFO"),
            "propagate": False,
        },
    },
}

# --- Transport and browser security ------------------------------------------------------
# Production values are the default whenever DEBUG is off; each can be overridden.

# HTTPS only. Behind a TLS-terminating proxy set TRUST_X_FORWARDED_PROTO=true, or Django
# sees plain HTTP and redirects forever.
SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", not DEBUG)
if env_bool("TRUST_X_FORWARDED_PROTO", False):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
# HSTS: browsers refuse plain HTTP to this host for a year (sent on HTTPS responses only).
# Preload is opt-in because leaving the preload list takes months.
SECURE_HSTS_SECONDS = int(env("SECURE_HSTS_SECONDS", "0" if DEBUG else "31536000"))
SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("SECURE_HSTS_INCLUDE_SUBDOMAINS", True)
SECURE_HSTS_PRELOAD = env_bool("SECURE_HSTS_PRELOAD", False)
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"

# Session and CSRF cookies are used by /admin and the API docs only.
SESSION_COOKIE_SECURE = env_bool("SESSION_COOKIE_SECURE", not DEBUG)
CSRF_COOKIE_SECURE = env_bool("CSRF_COOKIE_SECURE", not DEBUG)
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"

# CSP for everything Django renders (JSON, admin, API docs): only same-origin resources,
# no plugins, no framing, no <base> rewriting. The docs view widens it for its CDN assets.
CONTENT_SECURITY_POLICY = {
    "DIRECTIVES": {
        "default-src": [SELF],
        "script-src": [SELF],
        "style-src": [SELF],
        "img-src": [SELF, "data:"],
        "connect-src": [SELF],
        "object-src": [NONE],
        "base-uri": [NONE],
        "frame-ancestors": [NONE],
        "form-action": [SELF],
    }
}

# CORS: the SPA is served same-origin (through a proxy), so no other origin may read API
# responses unless listed here. Credentials (cookies) are never shared cross-origin.
CORS_ALLOWED_ORIGINS = [o for o in env("CORS_ALLOWED_ORIGINS", "").split(",") if o]
CORS_ALLOW_CREDENTIALS = False
CORS_URLS_REGEX = r"^/api/.*$"
