from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("menu", "0004_option_allow_extra_portions"),
    ]

    operations = [
        migrations.AddField(
            model_name="optiongroup",
            name="max_portions",
            field=models.PositiveSmallIntegerField(blank=True, null=True),
        ),
    ]
