"""Production public-design preflight; read-only, no deployment or approval.

A successful report is configuration/schema evidence, not permission to
publish, a capacity guarantee, a real browser test or a vote readiness check.
"""
import json
import os

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.db.migrations.recorder import MigrationRecorder

from companies.management.commands.audit_release_readiness_v220 import REQUIRED_MIGRATIONS
from companies.management.commands.profile_discovery_v225 import SCENARIOS, profile_discovery
from criteria_v2.sufficiency_v208 import configured_threshold

# Include existing admin/Claude schema and the verified-map review schema.
# Never create or migrate any table from this command.
MIGRATIONS = (*REQUIRED_MIGRATIONS,
              ('criteria_v2', '0006_criteriaclaudecomparison_v233'),
              ('locations', '0002_companylocationreviewevent'))
DISABLED_FLAGS = (
    'JOBIEW_HOMEPAGE_PREVIEW_ENABLED',
    'JOBIEW_HOMEPAGE_STAGING_ENABLED',
    'JOBIEW_HOME_V210_PREVIEW_ENABLED',
    'JOBIEW_COMPANY_V210_PREVIEW_ENABLED',
    'JOBIEW_VOTE_V216_PREVIEW_ENABLED',
    'JOBIEW_STAGING_RELEASED_AI_PREVIEW_ENABLED',
    'JOBIEW_DISCOVERY_INDEX_V229_ENABLED',
    'JOBIEW_DISCOVERY_INDEX_BUILD_V229_ENABLED',
    'JOBIEW_CHECKPOINT_STAGING_ENABLED',
    'JOBIEW_CHECKPOINT_IMPORT_STAGING_ENABLED',
    'JOBIEW_SIX_VOTING_WRITE_ENABLED',
    'JOBIEW_IDENTITY_VOTE_PROVIDER_ENABLED',
    'JOBIEW_IDENTITY_BINDING_INTERNAL_ENABLED',
    'JOBIEW_STAFF_LEGACY_HISTORY_V241_ENABLED',
    'JOBIEW_PUBLIC_PROOF_HISTORY_V241_ENABLED',
    'JOBIEW_PUBLIC_VOTE_TRANSPORT_V243_ENABLED',
    'JOBIEW_PROOF_HISTORY_BATCH_V242_ENABLED',
)


def preflight(*, scenario=None, kind='work', max_ms=None, max_queries=None,
              allow_proof_history=False):
    host = os.environ.get('JOBIEW_HOMEPAGE_PUBLIC_HOST', '').strip().lower()
    allowed = [str(item).lower() for item in settings.ALLOWED_HOSTS]
    host_ok = bool(host and host in allowed and
                   all(h and not h.startswith('.') and
                       not any(c in h for c in ('*', '/', ':')) for h in allowed)
                   and ('https://' + host) in settings.CSRF_TRUSTED_ORIGINS)
    try:
        threshold = configured_threshold()
    except ValueError:
        threshold = None
    history_flag = os.environ.get('JOBIEW_PUBLIC_PROOF_HISTORY_V241_ENABLED', '0')
    history_allowed = (history_flag == '0' or (
        allow_proof_history and history_flag == '1'
        and os.environ.get('JOBIEW_HOMEPAGE_PUBLIC_ENABLED', '0') == '1'
        and os.environ.get('JOBIEW_PUBLIC_DESIGN_V236_ENABLED', '0') == '1'
        and all(os.environ.get(key, '0') == '1' for key in (
            'JOBIEW_DUAL6_PUBLICATION_ENABLED',
            'JOBIEW_GPT6_APPROVED_PUBLICATION_ENABLED',
            'JOBIEW_COMPANY_RELEASE_ONLY_ENABLED'))))
    gates = {
        'valid_sufficiency_threshold': threshold is not None,
        'production_postgresql': (connection.vendor == 'postgresql' and
                                  str(connection.settings_dict.get('NAME')) == 'jobiew'),
        'non_debug': not settings.DEBUG,
        'https_and_secure_cookies': bool(settings.SECURE_SSL_REDIRECT and
                                        settings.SESSION_COOKIE_SECURE and
                                        settings.CSRF_COOKIE_SECURE),
        'explicit_public_host': host_ok,
        'staging_and_vote_flags_off': all(os.environ.get(flag, '0') == '0'
                                         for flag in DISABLED_FLAGS
                                         if flag != 'JOBIEW_PUBLIC_PROOF_HISTORY_V241_ENABLED'),
        'proof_history_scope_allowed': history_allowed,
        'trusted_identity_providers_empty': not os.environ.get('JOBIEW_IDENTITY_TRUSTED_PROVIDERS', '').strip(),
        'valid_public_design_switches': all(os.environ.get(flag, '0') in ('0', '1')
                                           for flag in ('JOBIEW_HOMEPAGE_PUBLIC_ENABLED',
                                                        'JOBIEW_PUBLIC_DESIGN_V236_ENABLED')),
    }
    report = {
        'version': 'check_public_design_v238',
        'mode': 'READ_ONLY',
        'gates': gates,
        'configuration_ready': all(gates.values()),
        'sufficiency_threshold': threshold,
        'migrations': None,
        'configuration_and_schema_ready': False,
        'candidate_requested': os.environ.get('JOBIEW_PUBLIC_DESIGN_V236_ENABLED', '0') == '1',
        'legacy_public_home_requested': os.environ.get('JOBIEW_HOMEPAGE_PUBLIC_ENABLED', '0') == '1',
        'benchmark': None,
        'benchmark_within_budget': None,
        'public_launch_approved': False,
        'identity_voting_ready': False,
        'public_proof_history_requested': history_flag == '1',
        'writes_performed': False,
        'secrets_or_source_text_in_report': False,
    }
    if not report['configuration_ready']:
        return report
    applied = MigrationRecorder(connection).applied_migrations()
    report['migrations'] = {f'{app}.{name}': (app, name) in applied
                            for app, name in MIGRATIONS}
    report['configuration_and_schema_ready'] = all(report['migrations'].values())
    if scenario and report['configuration_and_schema_ready']:
        # Existing bounded query-count guarded service; no HTTP impersonation,
        # no mutation of flags and no staging-only index on production.
        benchmark = profile_discovery(kind=kind, scenario=scenario)
        # Whitelist the returned metrics, not SQL or source identifiers.
        report['benchmark'] = {k: benchmark[k] for k in (
            'kind', 'scenario', 'status', 'elapsed_ms', 'select_query_count',
            'matching_companies', 'companies_on_current_page')}
        report['benchmark_within_budget'] = (
            benchmark['status'] == 'COMPLETE'
            and benchmark['elapsed_ms'] <= max_ms
            and benchmark['select_query_count'] <= max_queries)
    return report


class Command(BaseCommand):
    help = 'Read-only configuration/schema preflight and optional ONE bounded discovery probe.'

    def add_arguments(self, parser):
        parser.add_argument('--assert-ready', action='store_true')
        parser.add_argument('--allow-proof-history', action='store_true',
                            help='Permit only the validated public AI history flag; never vote or staging.')
        parser.add_argument('--scenario', choices=SCENARIOS)
        parser.add_argument('--kind', choices=('work', 'interview'), default='work')
        parser.add_argument('--max-ms', type=int)
        parser.add_argument('--max-queries', type=int)

    def handle(self, *args, **opts):
        scenario = opts['scenario']
        ms, queries = opts['max_ms'], opts['max_queries']
        if scenario:
            if ms is None or queries is None or not (1 <= ms <= 60000 and 1 <= queries <= 15000):
                raise CommandError('A scenario requires explicit bounded latency and query budgets')
        elif ms is not None or queries is not None:
            raise CommandError('Budgets require a scenario')
        try:
            report = preflight(scenario=scenario, kind=opts['kind'],
                               max_ms=ms, max_queries=queries,
                               allow_proof_history=opts['allow_proof_history'])
        except (RuntimeError, ValueError):
            raise CommandError('PUBLIC_DESIGN_READ_ONLY_PROBE_STOPPED') from None
        self.stdout.write(json.dumps(report, ensure_ascii=False, sort_keys=True))
        self.stdout.write('PREFLIGHT_ONLY_NOT_PUBLIC_LAUNCH_APPROVAL')
        if opts['assert_ready'] and (not report['configuration_and_schema_ready']
                or (scenario and not report['benchmark_within_budget'])):
            raise CommandError('PUBLIC_DESIGN_PREFLIGHT_FAILED')
