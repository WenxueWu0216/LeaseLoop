"""Two simultaneous tour writes must not double-book a unit.

The serializer's overlap check is a read followed by a write, so two requests can both
read "free" before either saves. These tests hold both requests at a barrier right after
validation, which makes that interleaving happen on every run instead of by luck.
"""

import threading
from datetime import timedelta

import pytest
from django.db import connection
from django.utils import timezone

from apps.crm import serializers
from apps.crm.models import Tour

from .factories import ProspectFactory, TourFactory, UnitFactory

pytestmark = pytest.mark.django_db(transaction=True)

OVERLAP_ERROR = {"start": ["Another tour of this unit overlaps that time."]}


def race(monkeypatch, calls):
    """Run each call in its own thread, with all of them passing validation together."""
    barrier = threading.Barrier(len(calls))
    validate = serializers.TourSerializer.validate

    def validate_then_wait(self, attrs):
        attrs = validate(self, attrs)
        barrier.wait(timeout=10)  # every request has passed the overlap check
        return attrs

    monkeypatch.setattr(serializers.TourSerializer, "validate", validate_then_wait)
    responses = [None] * len(calls)

    def run(i, call):
        try:
            responses[i] = call()
        finally:
            connection.close()  # each thread has its own connection

    threads = [threading.Thread(target=run, args=(i, c)) for i, c in enumerate(calls)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    return sorted(responses, key=lambda r: r.status_code)


def slot(start, minutes=30):
    return {"start": start.isoformat(), "end": (start + timedelta(minutes=minutes)).isoformat()}


def test_simultaneous_creates_book_the_unit_once(monkeypatch, api_for, manager, org):
    unit = UnitFactory(property__organization=org)
    start = timezone.now().replace(microsecond=0) + timedelta(days=3)
    payloads = [
        {"prospect": ProspectFactory(organization=org).pk, "unit": unit.pk, **slot(start)},
        # Overlaps by 15 minutes rather than matching exactly.
        {
            "prospect": ProspectFactory(organization=org).pk,
            "unit": unit.pk,
            **slot(start + timedelta(minutes=15)),
        },
    ]
    clients = [api_for(manager), api_for(manager)]

    ok, rejected = race(
        monkeypatch,
        [
            lambda c=c, p=p: c.post("/api/tours/", p, format="json")
            for c, p in zip(clients, payloads, strict=True)
        ],
    )

    assert ok.status_code == 201
    assert rejected.status_code == 400 and rejected.json() == OVERLAP_ERROR
    assert Tour.objects.filter(unit=unit, status=Tour.Status.SCHEDULED).count() == 1


def test_simultaneous_reschedules_into_one_slot(monkeypatch, api_for, manager, org):
    unit = UnitFactory(property__organization=org)
    start = timezone.now().replace(microsecond=0) + timedelta(days=3)
    tours = [
        TourFactory(prospect=ProspectFactory(organization=org), unit=unit, start=start),
        TourFactory(
            prospect=ProspectFactory(organization=org), unit=unit, start=start + timedelta(hours=1)
        ),
    ]
    target = slot(start + timedelta(hours=3))
    clients = [api_for(manager), api_for(manager)]

    ok, rejected = race(
        monkeypatch,
        [
            lambda c=c, t=t: c.patch(f"/api/tours/{t.pk}/", target, format="json")
            for c, t in zip(clients, tours, strict=True)
        ],
    )

    assert ok.status_code == 200
    assert rejected.status_code == 400 and rejected.json() == OVERLAP_ERROR
    moved = Tour.objects.filter(unit=unit, start=start + timedelta(hours=3))
    assert moved.count() == 1


def test_model_validation_reports_the_overlap(org):
    """Admin forms run validate_constraints(); they get the same message, not a 500."""
    from django.core.exceptions import ValidationError

    unit = UnitFactory(property__organization=org)
    start = timezone.now().replace(microsecond=0) + timedelta(days=3)
    taken = TourFactory(prospect=ProspectFactory(organization=org), unit=unit, start=start)
    clash = Tour(
        organization=org,
        prospect=taken.prospect,
        unit=unit,
        start=start + timedelta(minutes=10),
        end=start + timedelta(minutes=40),
    )
    with pytest.raises(ValidationError, match="overlaps that time"):
        clash.validate_constraints()
    clash.status = Tour.Status.CANCELED  # only scheduled tours hold the slot
    clash.validate_constraints()


def test_migration_cancels_existing_overlaps_before_adding_the_constraint():
    from django.db.migrations.executor import MigrationExecutor

    before = [("crm", "0004_prospect_list_order_index")]
    MigrationExecutor(connection).migrate(before)
    try:
        unit = UnitFactory()
        prospect = ProspectFactory(organization=unit.organization)
        start = timezone.now().replace(microsecond=0) + timedelta(days=3)

        def tour(offset, **kw):
            return TourFactory(
                prospect=prospect, unit=unit, start=start + timedelta(minutes=offset), **kw
            )

        first = tour(0)  # [0, 30)
        overlaps_first = tour(15, notes="Gate code 1234")  # [15, 45): canceled
        overlaps_only_canceled = tour(40)  # [40, 70): fine once the one above is gone
        already_canceled = tour(0, status=Tour.Status.CANCELED)
        other_unit = TourFactory(prospect=prospect, start=start)
    finally:
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def status(t):
        t.refresh_from_db()
        return t.status

    assert status(first) == Tour.Status.SCHEDULED
    assert status(overlaps_only_canceled) == Tour.Status.SCHEDULED
    assert status(other_unit) == Tour.Status.SCHEDULED
    assert status(already_canceled) == Tour.Status.CANCELED
    assert status(overlaps_first) == Tour.Status.CANCELED
    assert overlaps_first.notes == (
        f"Gate code 1234\n[Canceled automatically: overlapped tour #{first.pk} of the same unit.]"
    )
