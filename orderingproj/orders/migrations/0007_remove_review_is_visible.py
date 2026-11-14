from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('orders', '0006_supportrequest'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='review',
            name='is_visible',
        ),
    ]
