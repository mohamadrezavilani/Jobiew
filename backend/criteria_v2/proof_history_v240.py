"""Proof-bound capture-time AI observations; no public endpoint or automatic backfill.

V1 numeric snapshots do not record their contributing rows. V2 stores only
private SHA256 contribution commitments plus the numeric aggregate and threshold.
A commitment is not a secret or an authorization; it is checked against live
released rows and the exact current release. Never serialize commitments.
"""
import hashlib
import json
import re

from django.db import transaction
from django.utils import timezone

from companies.public_scorecard_v210 import approved_ai_source
from experiences.job_families_v211 import FAMILY_KEYS, current_family_experience_ids
from .registry import axes_for
from .sufficiency_contract_v208 import make_sufficiency
from .sufficiency_v208 import _approved_dimension_rows, configured_threshold
from .publication_state_v231 import release_flags_enabled
from .public_snapshot_v212 import make_safe_payload, snapshot_payload_is_valid

SCHEMA_V2 = 'public_six_snapshot_v2'
MAX_CONTRIBUTIONS = 6000
MAX_POINTS = 24
_HEX = re.compile(r'[0-9a-f]{64}\Z')


def _sha(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(',', ':')).encode('utf8')).hexdigest()


def proof_fingerprint(release_id, kind, family, data):
    return _sha([SCHEMA_V2, release_id, kind, family or '', 'ai', data])


def _commitment(release_id, kind, family, row):
    # Internal commitment, not anonymization. Includes scope and release to
    # prevent transplant across observations; never returned by a public API.
    return _sha([SCHEMA_V2, 'contribution', release_id, kind, family or '', list(row)])


def proof_payload_valid(data, kind):
    if not isinstance(data, dict) or set(data) != {'aggregate', 'threshold', 'commitments'}:
        return False
    if not snapshot_payload_is_valid(data['aggregate'], kind):
        return False
    threshold = data['threshold']
    tokens = data['commitments']
    if (type(threshold) is not int or not 2 <= threshold <= 1000
            or not isinstance(tokens, list) or not 1 <= len(tokens) <= MAX_CONTRIBUTIONS
            or any(not isinstance(t, str) or not _HEX.fullmatch(t) for t in tokens)
            or tokens != sorted(set(tokens))):
        return False
    axes = data['aggregate']['axes']
    return (sum(row['count'] for row in axes) == len(tokens)
            and all(row['sufficiency'] == (
                'insufficient' if row['count'] == 0 else
                'sufficient' if row['count'] >= threshold else 'partial')
                for row in axes))


def _validate_scope(kind, family):
    axes_for(kind)
    if family is not None and (kind != 'work' or family not in FAMILY_KEYS):
        raise ValueError('Invalid history scope')


def _latest(company):
    from .models import CriteriaCompanyReleaseEvent
    return (CriteriaCompanyReleaseEvent.objects.filter(company=company)
            .order_by('-created_at', '-pk').first())


def _live_rows(company, kind, family):
    """Only the existing audited, release-gated producer is authoritative."""
    if not release_flags_enabled():
        return None, {}
    release = _latest(company)
    if (release is None or release.decision != 'published'
            or not isinstance(release.approved_runs, dict) or not release.approved_runs):
        return None, {}
    # Reload company status; a cached caller object cannot preserve eligibility.
    from companies.models import Company
    company = Company.objects.get(pk=company.pk)
    rows = _approved_dimension_rows(company, kind)
    if family:
        eligible_ids = current_family_experience_ids(company, family)
        rows = [row for row in rows if row[0] in eligible_ids]
    unique = set(rows)
    if len(unique) > MAX_CONTRIBUTIONS or len({(r[0], r[1]) for r in unique}) != len(unique):
        return None, {}
    latest = _latest(company)
    if (latest is None or latest.pk != release.pk or latest.decision != 'published'
            or latest.approved_runs != release.approved_runs or not release_flags_enabled()):
        return None, {}
    return release, {_commitment(release.pk, kind, family, row): row for row in unique}


def _aggregate(kind, rows, threshold):
    rows = list(rows)
    coverage = len({row[0] for row in rows})
    scope = make_sufficiency(kind, coverage, rows, threshold=threshold)
    scope['used_experience_count'] = coverage
    return make_safe_payload(approved_ai_source(kind, {'has_scores': scope['has_scores'], 'scope':scope}))


@transaction.atomic
def capture_proof_observation(company, *, kind='work', family=None, apply=False):
    """Bounded capture of current state only; no historical dates accepted."""
    from .models import CriteriaPublicScoreSnapshot
    from companies.models import Company
    _validate_scope(kind, family)
    if apply:
        company = Company.objects.select_for_update().get(pk=company.pk)
    release, live = _live_rows(company, kind, family)
    if not release or not live:
        return {'eligible':False, 'created':False, 'reason':'no_current_proof'}
    threshold = configured_threshold()
    data = {'aggregate':_aggregate(kind, live.values(), threshold),
            'threshold':threshold, 'commitments':sorted(live)}
    if not proof_payload_valid(data, kind):
        return {'eligible':False, 'created':False, 'reason':'invalid_aggregate'}
    digest = proof_fingerprint(release.pk, kind, family, data)
    previous = (CriteriaPublicScoreSnapshot.objects.filter(company=company,
        source_kind=kind, family=family or '', source='ai', schema_version=SCHEMA_V2)
        .order_by('-captured_at', '-pk').first())
    if previous and previous.fingerprint == digest:
        return {'eligible':True, 'created':False, 'reason':'already_current'}
    if not apply:
        return {'eligible':True, 'created':False, 'reason':'dry_run_would_insert'}
    # Re-evaluate the full proof set immediately before append. Read-time
    # revalidation is still necessary for revocation after this transaction.
    fresh_release, fresh = _live_rows(company, kind, family)
    if (not fresh_release or fresh_release.pk != release.pk or fresh != live
            or fresh_release.approved_runs != release.approved_runs
            or configured_threshold() != threshold):
        return {'eligible':False, 'created':False, 'reason':'state_changed'}
    CriteriaPublicScoreSnapshot.objects.create(company=company, release_event=release,
        source_kind=kind, source='ai', family=family or '', schema_version=SCHEMA_V2,
        data=data, fingerprint=digest)
    return {'eligible':True, 'created':True, 'reason':'captured_now'}


def validated_observations(company, *, kind='work', family=None):
    """Internal numeric-only reader. Reject each invalid point as a whole.

    A former contributor must STILL pass source rights, classification,
    current receipt, scope and score checks. A changed release excludes
    every older point. V1 is intentionally never promoted. No public caller.
    """
    from .models import CriteriaPublicScoreSnapshot
    _validate_scope(kind, family)
    release, live = _live_rows(company, kind, family)
    if not release or not live:
        return []
    candidates = CriteriaPublicScoreSnapshot.objects.filter(company=company,
        release_event=release, source_kind=kind, source='ai', family=family or '',
        schema_version=SCHEMA_V2).order_by('-captured_at', '-pk')[:MAX_POINTS]
    points = []
    gap = False
    for row in reversed(list(candidates)):
        data = row.data
        if (not proof_payload_valid(data, kind)
                or row.captured_at > timezone.now() or row.captured_at < release.created_at
                or row.fingerprint != proof_fingerprint(release.pk, kind, family, data)):
            gap = True
            continue
        if not all(token in live for token in data['commitments']):
            gap = True
            continue
        observed = [live[token] for token in data['commitments']]
        aggregate = _aggregate(kind, observed, data['threshold'])
        if aggregate != data['aggregate']:
            gap = True
            continue
        points.append({'captured_at':row.captured_at, 'break_before': gap, **aggregate})
        gap = False
    if points:
        fresh_release, fresh = _live_rows(company, kind, family)
        if (not fresh_release or fresh_release.pk != release.pk
                or fresh_release.approved_runs != release.approved_runs or fresh != live):
            return []
    return points
