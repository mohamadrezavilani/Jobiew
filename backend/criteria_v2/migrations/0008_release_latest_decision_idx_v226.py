"""Accelerate newest publication decision lookups (no score or source data writes).

The index includes holds as well as publications, because choosing the latest
published row instead of the latest decision would silently undo revocations.
"""
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('criteria_v2', '0007_criteriapublicscoresnapshot_v212'),
    ]

    operations = [
        migrations.AddIndex(
            model_name='criteriacompanyreleaseevent',
            index=models.Index(
                fields=['company', '-created_at', '-id'],
                name='wi_release_company_latest',
            ),
        ),
    ]
