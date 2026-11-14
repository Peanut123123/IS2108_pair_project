from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("menu", "0005_optiongroup_max_portions"),
    ]

    operations = [
        migrations.AddField(
            model_name="option",
            name="exclusive",
            field=models.BooleanField(default=False),
        ),
    ]
