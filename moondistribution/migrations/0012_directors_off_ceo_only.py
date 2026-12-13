from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("moondistribution", "0011_scoring_fleet_factors_intel"),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="general",
            options={
                "default_permissions": (),
                "managed": False,
                "permissions": (
                    ("basic_access", "Can access Moon Distribution (view rounds, apply as CEO)"),
                    ("mining_officer", "Can manage rounds, moons and settings"),
                ),
            },
        ),
        migrations.AlterField(
            model_name="distributionsettings",
            name="allow_directors",
            field=models.BooleanField(
                default=False,
                help_text="Besides the CEO, also directors (Corptools role data) may apply for their corp.",
            ),
        ),
    ]
