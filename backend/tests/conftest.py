import sys
from pathlib import Path

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from apps.accounts.models import Membership

from .factories import MembershipFactory, OrganizationFactory

# Make the repo-level evals package (shared eval fixture) importable.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


@pytest.fixture(autouse=True)
def _clear_cache():
    """Throttle counters live in the cache; start every test with a fresh budget."""
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def org(db):
    return OrganizationFactory()


@pytest.fixture
def other_org(db):
    return OrganizationFactory()


@pytest.fixture
def manager(org):
    return MembershipFactory(organization=org, role=Membership.Role.PROPERTY_MANAGER).user


@pytest.fixture
def owner(org):
    return MembershipFactory(organization=org, role=Membership.Role.OWNER).user


@pytest.fixture
def read_only(org):
    return MembershipFactory(organization=org, role=Membership.Role.READ_ONLY).user


@pytest.fixture
def agent(org):
    return MembershipFactory(organization=org, role=Membership.Role.LEASING_AGENT).user


@pytest.fixture
def other_agent(org):
    return MembershipFactory(organization=org, role=Membership.Role.LEASING_AGENT).user


@pytest.fixture
def api_for():
    def make(user):
        client = APIClient()
        client.force_authenticate(user)
        return client

    return make


@pytest.fixture
def manager_client(api_for, manager):
    return api_for(manager)


@pytest.fixture
def agent_client(api_for, agent):
    return api_for(agent)


@pytest.fixture
def owner_client(api_for, owner):
    return api_for(owner)


@pytest.fixture
def read_only_client(api_for, read_only):
    return api_for(read_only)


@pytest.fixture
def outbox():
    from apps.integrations.outbound import LogBackend

    LogBackend.sent.clear()
    yield LogBackend.sent
    LogBackend.sent.clear()


@pytest.fixture
def eval_data(db):
    from evals import fixture

    return fixture.build()
