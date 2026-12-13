"""Remove the default add/change/delete/view permissions of ImportedStat.

ImportedStat is an internal test-data table and must not create permissions.
Django does not delete permissions of a model whose Meta changes, so they are removed here.
"""

from django.db import migrations


def remove_imported_stat_permissions(apps, schema_editor):
    """Delete the stale default permissions of the ImportedStat model."""
    ContentType = apps.get_model("contenttypes", "ContentType")
    Permission = apps.get_model("auth", "Permission")
    content_type = ContentType.objects.filter(app_label="moondistribution", model="importedstat").first()
    if content_type is not None:
        Permission.objects.filter(content_type=content_type).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("moondistribution", "0015_round_progress"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [
        migrations.RunPython(remove_imported_stat_permissions, migrations.RunPython.noop),
    ]
