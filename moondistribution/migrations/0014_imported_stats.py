from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("eveonline", "0025_remove_evecharacter_last_updated_and_more"),
        ("moondistribution", "0013_platforms_criterion"),
    ]

    operations = [
        migrations.CreateModel(
            name="ImportedStat",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("pvp", models.FloatField(default=0)),
                ("members", models.FloatField(default=0)),
                ("fleet", models.FloatField(default=0)),
                ("activity", models.FloatField(default=0)),
                (
                    "corporation",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="+",
                        to="eveonline.evecorporationinfo",
                    ),
                ),
                (
                    "round",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="imported_stats",
                        to="moondistribution.round",
                    ),
                ),
            ],
            options={"unique_together": {("round", "corporation")}},
        ),
    ]
