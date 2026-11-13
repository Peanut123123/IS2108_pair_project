from datetime import time

from django.db import migrations, models


def create_default_hours(apps, schema_editor):
    OpeningHours = apps.get_model('adminpanel', 'OpeningHours')
    for weekday in range(7):
        OpeningHours.objects.get_or_create(
            weekday=weekday,
            defaults={'open_time': time(11, 0), 'close_time': time(21, 0), 'is_closed': False},
        )


class Migration(migrations.Migration):

    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name='OpeningHours',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('weekday', models.PositiveSmallIntegerField(
                    choices=[(0, 'Monday'), (1, 'Tuesday'), (2, 'Wednesday'), (3, 'Thursday'),
                             (4, 'Friday'), (5, 'Saturday'), (6, 'Sunday')], unique=True)),
                ('open_time', models.TimeField(default=time(11, 0))),
                ('close_time', models.TimeField(default=time(21, 0))),
                ('is_closed', models.BooleanField(default=False, help_text='Tick if the shop is closed all day.')),
            ],
            options={'verbose_name_plural': 'opening hours', 'ordering': ['weekday']},
        ),
        migrations.RunPython(create_default_hours, migrations.RunPython.noop),
    ]
