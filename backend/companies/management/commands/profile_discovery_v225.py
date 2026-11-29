"""Read-only, bounded discovery performance probe for staging or VPS.

No authentication bypass endpoint is created: direct Python RequestFactory
invokes exactly the existing discovery service, never the staff HTTP view.
Only aggregate timings and counts leave the command. All ORM SQL is guarded
to SELECT/WITH, and no source text, IDs, names, user details or SQL is printed.
"""
import json
import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.test import RequestFactory

from companies.discovery_v211 import InvalidDiscoveryFilter, discovery_context
from criteria_v2.registry import axes_for


SCENARIOS = ('directory', 'score_sort', 'count_sort', 'min_eight', 'coverage_none')
MAX_SELECT_QUERIES = 15000


def profile_discovery(*, kind='work', scenario='directory'):
    """Measure exactly one bounded query without retaining raw SQL."""
    if kind not in ('work', 'interview') or scenario not in SCENARIOS:
        raise ValueError('Invalid discovery benchmark scenario')
    params = {'mode': kind}
    if scenario == 'score_sort':
        params['sort'] = 'ai_score'
    elif scenario == 'count_sort':
        params['sort'] = 'ai_count'
    elif scenario == 'min_eight':
        params['min_' + axes_for(kind)[0].key] = '8'
    elif scenario == 'coverage_none':
        params['coverage'] = 'none'
    request = RequestFactory().get('/internal/home-v210-preview/', data=params)
    count = 0

    def read_only_execute(execute, sql, params, many, context):
        nonlocal count
        # No SQL is logged or returned, even on errors. The discovery service
        # uses only Django ORM SELECT queries. Refuse any accidental writes.
        if not sql.lstrip().upper().startswith(('SELECT', 'WITH')):
            raise RuntimeError('DISALLOWED_NON_READ_ONLY_DISCOVERY_SQL')
        count += 1
        if count > MAX_SELECT_QUERIES:
            raise RuntimeError('DISCOVERY_QUERY_BUDGET_EXCEEDED')
        return execute(sql, params, many, context)

    start = time.perf_counter()
    outcome = 'COMPLETE'
    result_count = page_count = page_scored = None
    with connection.execute_wrapper(read_only_execute):
        try:
            result = discovery_context(request)
        except InvalidDiscoveryFilter:
            outcome = 'SAFETY_GUARD_STOPPED'
        else:
            result_count = result['company_count']
            page = list(result['page'].object_list)
            page_count = len(page)
            page_scored = sum(company.pk in result['scorecards'] for company in page)

    return {
        'version': 'profile_discovery_v225',
        'mode': 'READ_ONLY_SELECT_ONLY',
        'database_engine': connection.vendor,
        'kind': kind,
        'scenario': scenario,
        'status': outcome,
        'elapsed_ms': round((time.perf_counter() - start) * 1000, 1),
        'select_query_count': count,
        'matching_companies': result_count,
        'companies_on_current_page': page_count,
        'companies_with_released_ai_on_current_page': page_scored,
        'private_text_or_names_in_report': False,
        'sql_or_user_identifiers_in_report': False,
        'automatic_publication_or_voting': False,
        'exhaustive_load_test': False,
    }


class Command(BaseCommand):
    help = ('Read-only bounded discovery profiling. Measures global 6-axis '
            'filters and normal directory with no SQL or private data output.')

    def add_arguments(self, parser):
        parser.add_argument('--kind', choices=('work', 'interview'), default='work')
        parser.add_argument('--scenario', choices=SCENARIOS, default='directory')
        parser.add_argument('--assert-production-db', action='store_true',
                            help='Require DEBUG=0 and PostgreSQL named jobiew')

    def handle(self, *args, **opts):
        if opts['assert_production_db'] and (
                settings.DEBUG or connection.vendor != 'postgresql'
                or connection.settings_dict['NAME'] != 'jobiew'):
            raise CommandError('Production database guard did not pass')
        try:
            report = profile_discovery(kind=opts['kind'], scenario=opts['scenario'])
        except (RuntimeError, ValueError) as exc:
            raise CommandError('SAFE_DISCOVERY_BENCHMARK_STOPPED') from exc
        self.stdout.write(json.dumps(report, sort_keys=True, ensure_ascii=False))
        self.stdout.write('READ_ONLY_NO_PUBLICATION_OR_USER_VOTE_WRITES')
