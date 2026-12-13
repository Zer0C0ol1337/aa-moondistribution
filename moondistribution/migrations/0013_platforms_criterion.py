import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("moondistribution", "0012_directors_off_ceo_only"),
    ]

    operations = [
        migrations.AddField(
            model_name="distributionsettings",
            name="weight_platforms",
            field=models.PositiveSmallIntegerField(
                default=0,
                help_text="Discord / Mumble linked: players whose Alliance Auth account has a linked Discord or Mumble account. Only the registration counts, not the activity.",
                validators=[django.core.validators.MaxValueValidator(100)],
            ),
        ),
        migrations.AddField(
            model_name="corporationscore",
            name="platforms_linked",
            field=models.PositiveIntegerField(default=0, help_text="Players with a linked Discord or Mumble account."),
        ),
        migrations.AddField(
            model_name="corporationscore",
            name="score_platforms",
            field=models.FloatField(default=0),
        ),
    ]
