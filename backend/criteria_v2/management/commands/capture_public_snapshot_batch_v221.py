"""Manual, bounded batch capture of real currently released public AI scores.

Never invent past points. No schedule, public history endpoint, private source
material, or model calls. Every scope is rechecked live and locked by the
existing v212 single-company capture. No rows are written in dry-run.
"""
import json
import os

from django.core.management.base import BaseCommand, CommandError
from django.db.models import OuterRef, Subquery

from companies.models import Company
from criteria_v2.models import CriteriaCompanyReleaseEvent
from criteria_v2.public_snapshot_v212 import capture_current_ai_snapshot
from experiences.job_families_v211 import FAMILY_KEYS


MAX_BATCH = 10


def select_candidate_batch(*, after_id='', limit=3):
    """Latest release only; held/never-published companies not scanned.

    Checking the latest event at selection time is only an optimization;
    actual approval and source rights are checked again per company when
    capturing. Cursor sort order is stable and never assumes source dates.
    """
    if type(limit) is not int or not 1 <= limit <= MAX_BATCH:
        raise ValueError('Batch size must be between 1 and 10')
    if (not isinstance(after_id, str) or len(after_id) > 24
            or (after_id and (not after_id.isprintable()
                              or any(char.isspace() for char in after_id)))):
        raise ValueError('Invalid company cursor')
    latest = (CriteriaCompanyReleaseEvent.objects
              .filter(company_id=OuterRef('pk'))
              .order_by('-created_at', '-pk').values('decision')[:1])
    qs = Company.objects.annotate(_batch_latest_decision=Subquery(latest)).filter(
        _batch_latest_decision='published')
    if after_id:
        qs = qs.filter(pk__gt=after_id)
    rows = list(qs.order_by('pk')[:limit + 1])
    candidates = rows[:limit]
    next_cursor = candidates[-1].pk if len(rows) > limit else None
    return candidates, next_cursor


class Command(BaseCommand):
    help = ('Bounded, manual capture of CURRENT released AI scores; dry-run '
            'by default. No time-travel, public history API or model calls.')

    def add_arguments(self, parser):
        parser.add_argument('--after-id', default='')
        parser.add_argument('--limit', type=int, default=3)
        parser.add_argument('--kind', choices=('work', 'interview', 'both'),
                            default='both')
        parser.add_argument('--family', default='')
        parser.add_argument('--apply', action='store_true')
        parser.add_argument('--acknowledge-real-capture', action='store_true')

    def handle(self, *args, **options):
        apply = options['apply']
        if apply and not options['acknowledge_real_capture']:
            raise CommandError('BATCH_CAPTURE_REQUIRES_EXPLICIT_ACKNOWLEDGEMENT')
        if apply and os.environ.get(
                'JOBIEW_PUBLIC_SNAPSHOT_BATCH_CAPTURE_ENABLED', '0') != '1':
            raise CommandError('BATCH_CAPTURE_WRITE_FLAG_DISABLED')
        family = options['family'] or None
        if family and (family not in FAMILY_KEYS or options['kind'] != 'work'):
            raise CommandError('WORK_FAMILY_SCOPE_ONLY_ALLOWED_WITH_KIND_WORK')
        try:
            companies, next_cursor = select_candidate_batch(
                after_id=options['after_id'], limit=options['limit'])
        except ValueError as exc:
            raise CommandError('INVALID_BATCH_SELECTION') from exc
        kinds = ('work', 'interview') if options['kind'] == 'both' else (
            options['kind'],)
        reasons = {}
        inserted = would_insert = unchanged = ineligible = 0
        for company in companies:
            for kind in kinds:
                result = capture_current_ai_snapshot(
                    company, kind=kind, family=family, apply=apply)
                reason = result['reason']
                reasons[reason] = reasons.get(reason, 0) + 1
                if result['created']:
                    inserted += 1
                elif reason == 'dry_run_would_insert':
                    would_insert += 1
                elif reason == 'already_current':
                    unchanged += 1
                else:
                    ineligible += 1
        output = {
            'version':'capture_public_snapshot_batch_v221',
            'mode':'APPLY' if apply else 'DRY_RUN_READ_ONLY',
            'company_candidates_scanned':len(companies),
            'scope_checks':len(companies)*len(kinds),
            'batch_limit':options['limit'],
            'has_more_candidates':next_cursor is not None,
            'next_after_id':next_cursor,
            'inserted':inserted,
            'would_insert':would_insert,
            'already_current':unchanged,
            'ineligible_or_unpublished':ineligible,
            'reasons':reasons,
            'family_scope':family,
            'source_text_in_report':False,
            'user_identifiers_in_report':False,
            'historical_backfill':False,
            'public_history_api_enabled':False,
            'paid_api_calls':0,
            'automatic_publication_or_approval':False,
        }
        self.stdout.write(json.dumps(output, ensure_ascii=False, sort_keys=True))
