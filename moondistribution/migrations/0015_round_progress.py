from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("moondistribution", "0014_imported_stats"),
    ]

    operations = [
        migrations.AddField(
            model_name="round",
            name="progress_percent",
            field=models.PositiveSmallIntegerField(
                default=0, help_text="Progress of the running distribution in percent.",
            ),
        ),
        migrations.AddField(
            model_name="round",
            name="progress_label",
            field=models.CharField(blank=True, default="", max_length=120),
        ),
    ]
