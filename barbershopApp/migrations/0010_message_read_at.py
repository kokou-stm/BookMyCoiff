from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("barbershopApp", "0009_conversations_messages"),
    ]

    operations = [
        migrations.AddField(
            model_name="message",
            name="read_at",
            field=models.DateTimeField(blank=True, null=True, verbose_name="lu le"),
        ),
    ]
