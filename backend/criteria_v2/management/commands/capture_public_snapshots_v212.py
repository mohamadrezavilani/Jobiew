"""Manual capture of live public AI 6+6 state, not reconstructed historical scores."""
import json

from django.core.management.base import BaseCommand, CommandError
from companies.models import Company
from criteria_v2.public_snapshot_v212 import capture_current_ai_snapshot
from experiences.job_families_v211 import FAMILY_KEYS


class Command(BaseCommand):
    help = ('Capture numeric snapshots of CURRENT live published AI 6+6 data. '
            'Nothing is written without --apply and explicit acknowledgement.')

    def add_arguments(self, parser):
        parser.add_argument('--company-id', required=True)
        parser.add_argument('--kind', choices=('work', 'interview', 'both'), default='both')
        parser.add_argument('--family', default='')
        parser.add_argument('--apply', action='store_true')
        parser.add_argument('--acknowledge-real-capture', action='store_true')

    def handle(self, *args, **options):
        if options['apply'] and not options['acknowledge_real_capture']:
            raise CommandError('CAPTURE_REQUIRES_EXPLICIT_ACKNOWLEDGEMENT')
        family = options['family'] or None
        if family and (family not in FAMILY_KEYS or options['kind'] != 'work'):
            raise CommandError('FAMILY_SCOPE_ONLY_AVAILABLE_FOR_SINGLE_WORK_KIND')
        company_id = options['company_id']
        if len(company_id) > 24 or not company_id.strip():
            raise CommandError('INVALID_COMPANY_ID')
        try:
            company = Company.objects.get(pk=company_id)
        except Company.DoesNotExist:
            raise CommandError('COMPANY_NOT_FOUND') from None
        kinds = ('work', 'interview') if options['kind'] == 'both' else (options['kind'],)
        results = {}
        for kind in kinds:
            results[kind] = capture_current_ai_snapshot(
                company, kind=kind, family=family if kind == 'work' else None,
                apply=options['apply'],
            )
        self.stdout.write(json.dumps({
            'mode': 'APPLY' if options['apply'] else 'DRY_RUN_READ_ONLY',
            'company_id': company.pk, 'family': family, 'results': results,
            'source_text_in_report': False, 'historical_backfill': False,
            'public_history_api_enabled': False,
        }, sort_keys=True, ensure_ascii=False))
