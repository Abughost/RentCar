from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('apps', '0010_thread_message'),
    ]

    operations = [
        migrations.AddField(
            model_name='carprice',
            name='seven_to_thirty_day',
            field=models.IntegerField(null=True),
        ),
        migrations.AddField(
            model_name='carprice',
            name='over_thirty_day',
            field=models.IntegerField(null=True),
        ),
    ]
