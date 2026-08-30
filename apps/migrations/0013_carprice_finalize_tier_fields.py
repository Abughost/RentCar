from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('apps', '0012_carprice_backfill_tier_fields'),
    ]

    operations = [
        migrations.AlterField(
            model_name='carprice',
            name='seven_to_thirty_day',
            field=models.IntegerField(),
        ),
        migrations.AlterField(
            model_name='carprice',
            name='over_thirty_day',
            field=models.IntegerField(),
        ),
        migrations.RemoveField(
            model_name='carprice',
            name='seven_to_half_month',
        ),
        migrations.RemoveField(
            model_name='carprice',
            name='half_to_one_month',
        ),
    ]
