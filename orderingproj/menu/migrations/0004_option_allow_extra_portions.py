from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("menu", "0003_option_extra_portion_price"),
    ]

    operations = [
        migrations.AddField(
            model_name="option",
            name="allow_extra_portions",
            field=models.BooleanField(default=False),
        ),
    ]
