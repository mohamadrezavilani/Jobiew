"""Read-only independent staging gate; no production DB or private data reads."""
import json
import os
from importlib import import_module

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.db.migrations.recorder import MigrationRecorder

from companies.homepage_preview_v219 import isolated_staging_ai_preview_allowed


REQUIRED_MIGRATIONS = (
    ('experiences', '0003_experiencejobfamilyevent'),
    ('criteria_v2', '0007_criteriapublicscoresnapshot_v212'),
    ('criteria_v2', '0008_release_latest_decision_idx_v226'),
    ('criteria_v2', '0009_discovery_index_epoch_v229'),
    ('voting', '0002_verified_six_votes_v213'),
)


def index_trigger_catalog_ok():
    """Inspect PostgreSQL catalog only; no source, scores or writes.

    A migration receipt alone does not establish that the statement-level
    invalidation triggers are present and enabled on the resolved tables.
    This checks installation shape, not a privileged administrator's intent.
    """
    if connection.vendor != 'postgresql':
        return False
    migration = import_module('criteria_v2.migrations.0009_discovery_index_epoch_v229')
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_setting('session_replication_role')")
        if cursor.fetchone()[0] != 'origin':
            return False
        for index, table in enumerate(migration.DIRTY_TABLES, 1):
            cursor.execute("""
                SELECT EXISTS (
                    SELECT 1 FROM pg_trigger t
                    JOIN pg_proc p ON p.oid = t.tgfoid
                    WHERE t.tgrelid = to_regclass(%s)
                      AND t.tgname = %s
                      AND NOT t.tgisinternal
                      AND t.tgenabled IN ('O', 'A')
                      AND t.tgtype = 60
                      AND t.tgqual IS NULL
                      AND p.proname = 'jobiew_discovery_dirty_v229'
                      AND p.oid = to_regprocedure('jobiew_discovery_dirty_v229()')
                )
            """, [table, f'jb_disc_dirty_v229_{index:02d}'])
            if not cursor.fetchone()[0]:
                return False
    return True


def staging_guard_report(*, inspect_index=False):
    stage_host = os.environ.get('JOBIEW_HOMEPAGE_STAGING_HOST', '').strip().lower()
    public_host = os.environ.get('JOBIEW_HOMEPAGE_PUBLIC_HOST', '').strip().lower()
    hosts = [str(h).lower() for h in settings.ALLOWED_HOSTS]
    # The staging process must not accept the real public hostname or any
    # suffix/wildcard match. Host names are not printed, to keep logs minimal.
    host_exclusive = bool(
        stage_host and public_host and stage_host != public_host
        and hosts == [stage_host]
        and all('*' not in h and not h.startswith('.') for h in hosts)
    )
    secure_transport = (not settings.DEBUG
        and settings.SECURE_SSL_REDIRECT
        and settings.SESSION_COOKIE_SECURE
        and settings.CSRF_COOKIE_SECURE)
    released_gate = isolated_staging_ai_preview_allowed()
    ready_config = bool(host_exclusive and secure_transport and released_gate)
    report = {
        'version':'check_isolated_staging_v228',
        'mode':'READ_ONLY',
        'database_engine': connection.vendor,
        'separate_stage_database': (
            connection.vendor == 'postgresql'
            and str(connection.settings_dict.get('NAME')) != 'jobiew'
            and str(connection.settings_dict.get('NAME')) ==
                os.environ.get('JOBIEW_STAGING_DB_NAME', '')
            and bool(os.environ.get('JOBIEW_STAGING_DB_NAME'))),
        'host_exclusive': host_exclusive,
        'https_and_secure_cookies': secure_transport,
        'staff_staging_ai_flags_ok': released_gate,
        'public_direct_voting_disabled': (
            os.environ.get('JOBIEW_SIX_VOTING_WRITE_ENABLED', '0') == '0'
            and os.environ.get('JOBIEW_IDENTITY_VOTE_PROVIDER_ENABLED', '0') == '0'),
        'source_text_or_secrets_in_report': False,
        'publication_or_database_writes': False,
        'verified_real_source_rights': False,
    }
    # Run only a migration-record lookup when the staging *configuration* is
    # safe; never touch any experience/score table in this preflight.
    if ready_config:
        applied = MigrationRecorder(connection).applied_migrations()
        report['migrations'] = {
            f'{app}.{name}': (app, name) in applied
            for app, name in REQUIRED_MIGRATIONS
        }
    else:
        report['migrations'] = None
    report['configuration_ready'] = ready_config
    report['ready_for_staff_preview'] = bool(
        ready_config and all(report['migrations'].values()))
    report['index_audit_requested'] = inspect_index
    report['index_triggers_ok'] = None
    report['index_generation_current'] = None
    report['ready_for_index_preview'] = False
    if inspect_index and report['ready_for_staff_preview']:
        report['index_triggers_ok'] = index_trigger_catalog_ok()
        if report['index_triggers_ok']:
            from companies.discovery_index_v229 import current_index_generation
            report['index_generation_current'] = current_index_generation() is not None
        report['ready_for_index_preview'] = bool(
            report['index_triggers_ok'] and report['index_generation_current'])
    report['ready_for_public_cutover'] = False
    return report


class Command(BaseCommand):
    help = ('Fail-closed, read-only verification of isolated HTTPS staging '
            'database, publication gates and applied v2.1 migrations.')

    def add_arguments(self, parser):
        parser.add_argument('--assert-ready', action='store_true',
                            help='Exit nonzero unless staging is isolated and migrations applied')
        parser.add_argument('--assert-index-ready', action='store_true',
                            help='Also require all invalidation triggers and current enabled index generation')

    def handle(self, *args, **opts):
        report = staging_guard_report(inspect_index=opts['assert_index_ready'])
        self.stdout.write(json.dumps(report, ensure_ascii=False, sort_keys=True))
        self.stdout.write('STAGING_READ_ONLY_NO_PUBLIC_CUTOVER')
        if opts['assert_ready'] and not report['ready_for_staff_preview']:
            raise CommandError('STAGING_ISOLATION_OR_MIGRATION_GUARD_FAILED')
        if opts['assert_index_ready'] and not report['ready_for_index_preview']:
            raise CommandError('STAGING_INDEX_TRIGGER_OR_GENERATION_GUARD_FAILED')
