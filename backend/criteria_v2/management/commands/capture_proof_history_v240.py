"""Explicit bounded, internal capture/audit of proof-bound history."""
import json
from django.core.management.base import BaseCommand, CommandError
from companies.models import Company
from criteria_v2.proof_history_v240 import capture_proof_observation, validated_observations

class Command(BaseCommand):
    help = 'Read-only audit by default; optional explicitly acknowledged present-time capture.'

    def add_arguments(self, parser):
        parser.add_argument('--company-id', required=True)
        parser.add_argument('--kind', choices=('work','interview'), default='work')
        parser.add_argument('--family', default='')
        parser.add_argument('--apply', action='store_true')
        parser.add_argument('--acknowledge-real-capture', action='store_true')

    def handle(self, *args, **opts):
        if opts['apply'] and not opts['acknowledge_real_capture']:
            raise CommandError('CAPTURE_ACKNOWLEDGEMENT_REQUIRED')
        if not 1 <= len(opts['company_id']) <= 24:
            raise CommandError('INVALID_COMPANY_ID')
        try:
            company = Company.objects.get(pk=opts['company_id'])
            scope = {'kind':opts['kind'], 'family':opts['family'] or None}
            result = capture_proof_observation(company, apply=opts['apply'], **scope)
            count = len(validated_observations(company, **scope))
        except (Company.DoesNotExist, ValueError):
            raise CommandError('INVALID_HISTORY_SCOPE') from None
        self.stdout.write(json.dumps({'capture':result, 'validated_points':count,
            'mode':'APPLY' if opts['apply'] else 'READ_ONLY',
            'public_activation_performed':False, 'historical_backfill':False,
            'source_or_commitments_in_report':False}, sort_keys=True))
