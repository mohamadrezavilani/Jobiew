"""Manual resumable v2 history capture for currently published companies only.

No scheduler, provider call, flag changes, public activation or backdated data.
Writes require both an explicit acknowledgement and a distinct v2 write switch.
"""
import json
import os

from django.core.management.base import BaseCommand, CommandError
from criteria_v2.management.commands.capture_public_snapshot_batch_v221 import select_candidate_batch
from criteria_v2.proof_history_v240 import capture_proof_observation
from criteria_v2.publication_state_v231 import release_flags_enabled
from experiences.job_families_v211 import JOB_FAMILIES, FAMILY_KEYS

MAX_COMPANIES = 3


class Command(BaseCommand):
    help = 'Bounded proof-bound observation batch, dry-run unless explicitly enabled.'

    def add_arguments(self, parser):
        parser.add_argument('--after-id', default='')
        parser.add_argument('--limit', type=int, default=1)
        parser.add_argument('--kind', choices=('work', 'interview', 'both'), default='both')
        parser.add_argument('--family', default='')
        parser.add_argument('--include-work-families', action='store_true')
        parser.add_argument('--apply', action='store_true')
        parser.add_argument('--acknowledge-real-capture', action='store_true')

    def handle(self, *args, **opts):
        apply = opts['apply']
        if apply and not opts['acknowledge_real_capture']:
            raise CommandError('PROOF_BATCH_ACKNOWLEDGEMENT_REQUIRED')
        if apply and os.environ.get('JOBIEW_PROOF_HISTORY_BATCH_V242_ENABLED', '0') != '1':
            raise CommandError('PROOF_BATCH_WRITE_FLAG_DISABLED')
        if not 1 <= opts['limit'] <= MAX_COMPANIES:
            raise CommandError('PROOF_BATCH_LIMIT_INVALID')
        family = opts['family'] or None
        all_families = opts['include_work_families']
        if (family and (family not in FAMILY_KEYS or opts['kind'] != 'work' or all_families)
                or all_families and opts['kind'] == 'interview'):
            raise CommandError('INVALID_PROOF_HISTORY_SCOPE')
        scopes = []
        if opts['kind'] != 'interview':
            scopes.append(('work', family))
            if all_families:
                scopes.extend(('work', key) for key, _ in JOB_FAMILIES)
        if opts['kind'] != 'work':
            scopes.append(('interview', None))
        try:
            companies, cursor = select_candidate_batch(after_id=opts['after_id'], limit=opts['limit'])
        except ValueError:
            raise CommandError('INVALID_PROOF_BATCH_CURSOR') from None
        # Refuse apply when current publication gates are off, before any
        # capture. The read-only scan still reports current ineligibility.
        if apply and not release_flags_enabled():
            raise CommandError('PROOF_BATCH_PUBLICATION_GATES_OFF')
        reasons = {}
        inserted = 0
        for company in companies:
            for kind, selected_family in scopes:
                result = capture_proof_observation(company, kind=kind,
                    family=selected_family, apply=apply)
                reason = result['reason']
                reasons[reason] = reasons.get(reason, 0) + 1
                inserted += int(result['created'])
        self.stdout.write(json.dumps({
            'version':'capture_proof_history_batch_v242',
            'mode':'APPLY' if apply else 'READ_ONLY',
            'companies_examined':len(companies),
            'scope_checks':len(companies)*len(scopes),
            'inserted':inserted,
            'would_insert':reasons.get('dry_run_would_insert',0),
            'already_current':reasons.get('already_current',0),
            'reasons':reasons,
            'next_after_id':cursor,
            'has_more_candidates':cursor is not None,
            'historical_backfill':False,
            'public_activation_performed':False,
            'source_or_commitments_in_report':False,
            'paid_api_calls':0,
        }, sort_keys=True))
