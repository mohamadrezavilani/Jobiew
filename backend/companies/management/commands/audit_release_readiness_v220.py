"""Read-only release-readiness audit. Safe for the small production VPS.

Reports aggregate counts and gates only; no source story, company name, user,
identity digest, model response, token or secret is emitted. It never writes,
migrates, snapshots, publishes or calls an external service.
"""
import json
import os

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.db.migrations.recorder import MigrationRecorder
from django.db.models import OuterRef, Subquery

from companies.models import Company
from criteria_v2.models import (
    CriteriaAnalysis, CriteriaAxisScore, CriteriaCompanyReleaseEvent,
)
from criteria_v2.publication_state_v231 import (
    company_publication_state, release_flags_enabled,
)
from experiences.job_family_coverage_v220 import audited_family_coverage
from experiences.models import PublicExperience
from voting.identity_digest_v219 import identity_fingerprint_ready


REQUIRED_MIGRATIONS = (
    ('experiences', '0003_experiencejobfamilyevent'),
    ('criteria_v2', '0007_criteriapublicscoresnapshot_v212'),
    ('criteria_v2', '0008_release_latest_decision_idx_v226'),
    ('criteria_v2', '0009_discovery_index_epoch_v229'),
    ('voting', '0002_verified_six_votes_v213'),
)


def collect_release_readiness(*, live_sample=0):
    """No writes, permission mutations, rights assumptions or private data."""
    if type(live_sample) is not int or not 0 <= live_sample <= 10:
        raise ValueError('live_sample must be an integer from 0 to 10')
    applied = MigrationRecorder(connection).applied_migrations()
    schema = {f'{app}.{name}': (app, name) in applied
              for app, name in REQUIRED_MIGRATIONS}
    all_schema_present = all(schema.values())
    flags = {
        'dual6_publication': release_flags_enabled(),
        'public_design_v236_requested': os.environ.get('JOBIEW_PUBLIC_DESIGN_V236_ENABLED') == '1',
        'private_preview_enabled': (
            os.environ.get('JOBIEW_HOMEPAGE_PREVIEW_ENABLED') == '1'),
        'six_vote_write_requested': (
            os.environ.get('JOBIEW_SIX_VOTING_WRITE_ENABLED') == '1'),
        'identity_provider_requested': (
            os.environ.get('JOBIEW_IDENTITY_VOTE_PROVIDER_ENABLED') == '1'),
        'hmac_key_configured': identity_fingerprint_ready(),
    }
    report = {
        'version': 'jobiew_release_audit_v220',
        'mode': 'READ_ONLY',
        'database_engine': connection.vendor,
        'debug': settings.DEBUG,
        'schema': schema,
        'required_migrations_present': all_schema_present,
        'feature_flags': flags,
        'real_identity_provider_integration_present': False,
        'public_six_vote_endpoint_enabled': False,
        'source_text_in_report': False,
        'user_identifiers_in_report': False,
        'secrets_in_report': False,
        'automatic_publication_or_approval': False,
    }
    # Never access newly added tables if this server checkout has not
    # finished applying their migrations. The operator can safely run this
    # command to identify pending schema BEFORE migrate.
    if not all_schema_present:
        report['status'] = 'REQUIRED_MIGRATIONS_PENDING'
        report['data'] = None
        return report

    latest = (CriteriaCompanyReleaseEvent.objects
              .filter(company_id=OuterRef('pk'))
              .order_by('-created_at', '-pk')
              .values('decision')[:1])
    companies = Company.objects.annotate(_v220_latest=Subquery(latest))
    candidates = companies.filter(_v220_latest='published')
    total = companies.count()
    recent_releases = {
        'companies_with_latest_published_event': candidates.count(),
        'companies_with_latest_hold_event': companies.filter(
            _v220_latest='held').count(),
    }
    recent_releases['companies_without_release_event'] = (
        total - sum(recent_releases.values()))
    sample = {
        'requested': live_sample,
        'examined': 0,
        'visible_now': 0,
        'not_visible_now': 0,
        'exhaustive': False,
    }
    if live_sample:
        # A sample cannot be described as all publishable companies; rights,
        # source hash and proof are checked live for each sampled company.
        for company in candidates.order_by('pk')[:live_sample]:
            sample['examined'] += 1
            if company_publication_state(company)['visible_now']:
                sample['visible_now'] += 1
            else:
                sample['not_visible_now'] += 1
    report['data'] = {
        'companies_total': total,
        'experience_counts': {
            'work': PublicExperience.objects.filter(source_kind='work').count(),
            'interview': PublicExperience.objects.filter(source_kind='interview').count(),
        },
        'private_checkpoint_analysis_count': CriteriaAnalysis.objects.filter(
            raw_payload__engine='jobiew_gpt6_private_checkpoint_v218').count(),
        'scored_axes_total_all_engines': CriteriaAxisScore.objects.filter(
            score__isnull=False).count(),
        'job_family_coverage': audited_family_coverage(),
        'latest_release_event_summary': recent_releases,
        'sample_of_live_publication_proofs': sample,
    }
    report['status'] = 'AUDIT_COMPLETE_NOT_PUBLIC_LAUNCH_APPROVAL'
    return report


class Command(BaseCommand):
    help = ('Read-only aggregate audit: required migrations, public release '
            'candidate counts, work family reviews, and feature flags. '
            'No private narratives, user identifiers or secrets are printed.')

    def add_arguments(self, parser):
        parser.add_argument('--live-sample', type=int, default=0,
                            help='Recheck at most 10 latest-published companies live')
        parser.add_argument('--assert-migrations', action='store_true',
                            help='Fail if any required v2.1 schema migration is absent')
        parser.add_argument('--assert-production-db', action='store_true',
                            help='Fail unless Django targets non-debug PostgreSQL jobiew')

    def handle(self, *args, **options):
        if options['assert_production_db'] and (
                settings.DEBUG or connection.vendor != 'postgresql'
                or connection.settings_dict['NAME'] != 'jobiew'):
            raise CommandError('Production database guard did not pass')
        try:
            report = collect_release_readiness(live_sample=options['live_sample'])
        except ValueError as exc:
            raise CommandError('Invalid audit argument') from exc
        self.stdout.write(json.dumps(report, sort_keys=True, ensure_ascii=False))
        self.stdout.write('READ_ONLY_AUDIT_NO_PUBLICATION_OR_VOTE_WRITES')
        if options['assert_migrations'] and not report['required_migrations_present']:
            raise CommandError('Required v2.1 migrations are not yet applied')
