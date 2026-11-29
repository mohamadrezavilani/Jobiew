"""Non-public indexed scores. Every PostgreSQL input write revokes its epoch.

This migration creates EMPTY read-model tables. PostgreSQL\ntriggers are installed ONLY outside the production database named jobiew. It does not backfill stories,
scores, approvals or snapshots and never enables the index in public traffic.
Triggers fire on each statement, so raw SQL/bulk updates cannot leave a
previously ready projection silently authoritative.
"""
from django.db import migrations, models
import django.db.models.deletion


DIRTY_TABLES = (
    'companies_company',
    'experiences_publicexperience',
    'experiences_experiencereviewevent',
    'experiences_experiencejobfamilyevent',
    'criteria_v2_criteriaanalysis',
    'criteria_v2_criteriaaxisscore',
    'criteria_v2_criteriareviewevent',
    'criteria_v2_criteriascorereviewevent',
    'criteria_v2_checkpointapprovalreceipt',
    'criteria_v2_criteriacompanyreleaseevent',
)


def initialize_version(apps, schema_editor):
    State = apps.get_model('criteria_v2', 'CriteriaDiscoveryIndexState')
    State.objects.using(schema_editor.connection.alias).get_or_create(
        singleton=1, defaults={'generation': 0})


def install_triggers(apps, schema_editor):
    if (schema_editor.connection.vendor != 'postgresql'
            or schema_editor.connection.settings_dict.get('NAME') == 'jobiew'):
        # The first pilot is staging-only. Do NOT impose the global epoch
        # write lock on the limited production VPS merely by running migrate.
        # A future audited production rollout needs its own explicit migration.
        return
    schema_editor.execute("""
        CREATE FUNCTION jobiew_discovery_dirty_v229() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
          UPDATE criteria_v2_criteriadiscoveryindexstate
          SET generation = generation + 1, ready_generation = NULL
          WHERE singleton = 1;
          RETURN NULL;
        END
        $$;
    """)
    for index, table in enumerate(DIRTY_TABLES, 1):
        name = f'jb_disc_dirty_v229_{index:02d}'
        schema_editor.execute(
            f'CREATE TRIGGER {name} '
            'AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE '
            f'ON {table} FOR EACH STATEMENT '
            'EXECUTE FUNCTION jobiew_discovery_dirty_v229();')


def remove_triggers(apps, schema_editor):
    if (schema_editor.connection.vendor != 'postgresql'
            or schema_editor.connection.settings_dict.get('NAME') == 'jobiew'):
        return
    for index, table in enumerate(DIRTY_TABLES, 1):
        schema_editor.execute(
            f'DROP TRIGGER IF EXISTS jb_disc_dirty_v229_{index:02d} ON {table};')
    schema_editor.execute('DROP FUNCTION IF EXISTS jobiew_discovery_dirty_v229();')


class Migration(migrations.Migration):
    dependencies = [
        ('criteria_v2', '0008_release_latest_decision_idx_v226'),
        ('experiences', '0003_experiencejobfamilyevent'),
    ]

    operations = [
        migrations.CreateModel(
            name='CriteriaDiscoveryIndexState',
            fields=[
                ('singleton', models.PositiveSmallIntegerField(
                    primary_key=True, serialize=False, default=1)),
                ('generation', models.PositiveBigIntegerField(default=0)),
                ('building_generation', models.PositiveBigIntegerField(
                    null=True, blank=True)),
                ('ready_generation', models.PositiveBigIntegerField(
                    null=True, blank=True)),
                ('build_cursor', models.CharField(
                    max_length=24, blank=True, default='')),
                ('config_sha256', models.CharField(
                    max_length=64, blank=True, default='')),
            ],
        ),
        migrations.CreateModel(
            name='CriteriaDiscoveryIndexRow',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('source_kind', models.CharField(
                    max_length=16, choices=[
                        ('work', 'شرایط کاری'), ('interview', 'شرایط مصاحبه')])),
                ('family', models.CharField(max_length=40, blank=True, default='')),
                ('build_generation', models.PositiveBigIntegerField()),
                ('available', models.BooleanField(default=False)),
                ('coverage_count', models.PositiveIntegerField(default=0)),
                ('average', models.DecimalField(
                    max_digits=3, decimal_places=1, null=True, blank=True)),
                ('full_coverage', models.BooleanField(default=False)),
                ('all_sufficient', models.BooleanField(default=False)),
                ('source', models.JSONField(default=dict)),
                *[(f'score_{i}', models.DecimalField(
                    max_digits=3, decimal_places=1, null=True, blank=True))
                  for i in range(1, 7)],
                ('company', models.ForeignKey(
                    to='companies.company', on_delete=django.db.models.deletion.CASCADE,
                    related_name='discovery_index_rows')),
                ('release_event', models.ForeignKey(
                    to='criteria_v2.criteriacompanyreleaseevent',
                    on_delete=django.db.models.deletion.PROTECT,
                    null=True, blank=True)),
            ],
            options={
                'constraints': [
                    models.UniqueConstraint(
                        fields=['company', 'source_kind', 'family'],
                        name='wi_discidx_scope_unique')],
                'indexes': [
                    models.Index(
                        fields=['source_kind', 'family', 'available', '-average'],
                        name='wi_discidx_kind_average'),
                    models.Index(
                        fields=['source_kind', 'family', '-coverage_count'],
                        name='wi_discidx_kind_coverage'),
                ],
            },
        ),
        migrations.RunPython(initialize_version, migrations.RunPython.noop),
        migrations.RunPython(install_triggers, remove_triggers),
    ]
