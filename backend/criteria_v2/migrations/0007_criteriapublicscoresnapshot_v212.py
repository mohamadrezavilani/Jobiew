# Additive, capture-only history. No snapshot rows are backfilled by this migration.
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('criteria_v2', '0006_criteriaclaudecomparison_v233')]

    operations = [
        migrations.CreateModel(
            name='CriteriaPublicScoreSnapshot',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('source_kind', models.CharField(choices=[('work', 'شرایط کاری'), ('interview', 'شرایط مصاحبه')], max_length=16)),
                ('source', models.CharField(choices=[('ai', 'تحلیل متن‌ها')], default='ai', max_length=12)),
                ('family', models.CharField(blank=True, default='', max_length=40)),
                ('schema_version', models.CharField(default='public_six_snapshot_v1', max_length=30)),
                ('data', models.JSONField()),
                ('fingerprint', models.CharField(max_length=64)),
                ('captured_at', models.DateTimeField(auto_now_add=True)),
                ('company', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='public_score_snapshots', to='companies.company')),
                ('release_event', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='public_score_snapshots', to='criteria_v2.criteriacompanyreleaseevent')),
            ],
            options={
                'ordering': ('-captured_at', '-pk'),
                'indexes': [models.Index(fields=['company', 'source_kind', 'family', '-captured_at'],
                                         name='wi_pubshot_company_kind_ts')],
            },
        ),
    ]
