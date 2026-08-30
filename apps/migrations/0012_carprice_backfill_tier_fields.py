from django.db import migrations


def backfill_tiers(apps, schema_editor):
    CarPrice = apps.get_model('apps', 'CarPrice')
    for price in CarPrice.objects.all():
        price.seven_to_thirty_day = round((price.seven_to_half_month + price.half_to_one_month) / 2)
        price.over_thirty_day = price.half_to_one_month
        price.save(update_fields=['seven_to_thirty_day', 'over_thirty_day'])


def noop_reverse(apps, schema_editor):
    # Lossy merge — seven_to_half_month/half_to_one_month can't be reconstructed from the
    # single seven_to_thirty_day figure this migration produces, so reversing just leaves
    # the (still-present, at this point in the migration graph) old columns as they were
    # rather than guessing a split.
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('apps', '0011_carprice_add_new_tier_fields'),
    ]

    operations = [
        migrations.RunPython(backfill_tiers, noop_reverse),
    ]
