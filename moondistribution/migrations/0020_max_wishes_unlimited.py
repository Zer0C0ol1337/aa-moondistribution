"""Moon wishes: the limit is now optional; 32767 means no limit. Existing settings are switched to no limit."""

from django.core.validators import MinValueValidator
from django.db import migrations, models


def set_unlimited(apps, schema_editor):
    """Set the existing settings row to 'no limit' (32767)."""
    DistributionSettings = apps.get_model("moondistribution", "DistributionSettings")
    DistributionSettings.objects.update(max_wishes=32767)


class Migration(migrations.Migration):

    dependencies = [
        ("moondistribution", "0019_papentry_pap_participations"),
    ]

    operations = [
        migrations.AlterField(
            model_name="distributionsettings",
            name="max_wishes",
            field=models.PositiveSmallIntegerField(
                default=32767,
                help_text="Maximum number of moons a corp can put on its wishlist. 32767 = no limit.",
                validators=[MinValueValidator(1)],
            ),
        ),
        migrations.RunPython(set_unlimited, migrations.RunPython.noop),
    ]
