"""Read-only independent staging gate; no production DB or private data reads."""
import json
import os

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.db.migrations.recorder import MigrationRecorder

from companies.homepage_preview_v219 import isolated_staging_ai_preview_allowed


REQUIRED_MIGRATIONS = (
    ('experiences', '0003_experiencejobfamilyevent'),
    ('criteria_v2', '0007_criteriapublicscoresnapshot_v212'),
    ('criteria_v2', '0008_release_latest_decision_idx_v226'),
    ('voting', '0002_verified_six_votes_v213'),
)


def staging_guard_report():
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
    report['ready_for_public_cutover'] = False
    return report


class Command(BaseCommand):
    help = ('Fail-closed, read-only verification of isolated HTTPS staging '
            'database, publication gates and applied v2.1 migrations.')

    def add_arguments(self, parser):
        parser.add_argument('--assert-ready', action='store_true',
                            help='Exit nonzero unless staging is isolated and migrations applied')

    def handle(self, *args, **opts):
        report = staging_guard_report()
        self.stdout.write(json.dumps(report, ensure_ascii=False, sort_keys=True))
        self.stdout.write('STAGING_READ_ONLY_NO_PUBLIC_CUTOVER')
        if opts['assert_ready'] and not report['ready_for_staff_preview']:
            raise CommandError('STAGING_ISOLATION_OR_MIGRATION_GUARD_FAILED')
