"""Let the database refuse overlapping SCHEDULED tours of a unit.

Before this, the only guard was a read-then-write check in TourSerializer.validate, so
concurrent requests could already have double-booked units. Those overlaps would make
the constraint fail to build, so they are resolved first: per unit, the earliest-booked
tour (lowest id) keeps its slot and any later one that overlaps a kept tour is set to
CANCELED, with a note saying which tour it clashed with. Nothing is deleted.

The table is locked against writes from the cleanup until the constraint exists, so no
new overlap can slip in between the two steps. Reversing removes the constraint but does
not un-cancel tours.
"""

import django.contrib.postgres.constraints
from django.conf import settings
from django.db import migrations, models

import apps.crm.models

FIND_UNITS_WITH_OVERLAPS = """
    SELECT DISTINCT a.unit_id
    FROM crm_tour a
    JOIN crm_tour b
      ON b.unit_id = a.unit_id
     AND b.id > a.id
     AND b.start < a."end"
     AND a.start < b."end"
    WHERE a.status = 'SCHEDULED' AND b.status = 'SCHEDULED'
"""


def cancel_overlapping_tours(apps, schema_editor):
    Tour = apps.get_model("crm", "Tour")
    with schema_editor.connection.cursor() as cursor:
        # Blocks inserts and updates (not reads) until the migration commits.
        cursor.execute("LOCK TABLE crm_tour IN SHARE ROW EXCLUSIVE MODE")
        cursor.execute(FIND_UNITS_WITH_OVERLAPS)
        unit_ids = [row[0] for row in cursor.fetchall()]

    canceled = []
    for unit_id in unit_ids:
        kept = []
        for tour in Tour.objects.filter(unit_id=unit_id, status="SCHEDULED").order_by("id"):
            clash = next((k for k in kept if tour.start < k.end and k.start < tour.end), None)
            if clash is None:
                kept.append(tour)
                continue
            tour.status = "CANCELED"
            note = f"[Canceled automatically: overlapped tour #{clash.pk} of the same unit.]"
            tour.notes = f"{tour.notes}\n{note}" if tour.notes else note
            canceled.append(tour)
    Tour.objects.bulk_update(canceled, ["status", "notes"], batch_size=1000)
    if canceled:
        ids = ", ".join(str(t.pk) for t in canceled)
        print(f"\n  Canceled {len(canceled)} overlapping scheduled tour(s): {ids}")


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0005_externalidentity"),
        ("crm", "0004_prospect_list_order_index"),
        ("properties", "0002_inbound_routing"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # GiST needs btree_gist for the plain "unit_id =" part of the constraint. It is a
        # trusted extension (PG 13+), so the database owner can create it. Left in place
        # on reverse: other objects may use it.
        migrations.RunSQL(
            "CREATE EXTENSION IF NOT EXISTS btree_gist", reverse_sql=migrations.RunSQL.noop
        ),
        migrations.RunPython(cancel_overlapping_tours, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="tour",
            constraint=django.contrib.postgres.constraints.ExclusionConstraint(
                condition=models.Q(("status", "SCHEDULED")),
                expressions=[
                    ("unit", "="),
                    (apps.crm.models.TsTzRange("start", "end"), "&&"),
                ],
                name="tour_no_overlap_per_unit",
                violation_error_message="Another tour of this unit overlaps that time.",
            ),
        ),
    ]
