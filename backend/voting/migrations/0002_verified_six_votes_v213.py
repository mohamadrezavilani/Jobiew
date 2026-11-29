# Additive. Existing five-axis history remains unmodified and ineligible.
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('voting', '0001_initial')]
    operations = [
        migrations.AddField(
            model_name='identityverification',
            name='subject_digest',
            field=models.CharField(blank=True, max_length=64, null=True, unique=True),
        ),
        migrations.AddField(
            model_name='voterevision',
            name='criteria_version',
            field=models.CharField(blank=True, default='', max_length=24),
        ),
        migrations.AddField(
            model_name='voterevision',
            name='source_kind',
            field=models.CharField(blank=True, default='', max_length=16),
        ),
        migrations.AddField(
            model_name='voterevision',
            name='job_family',
            field=models.CharField(blank=True, default='', max_length=40),
        ),
    ]
