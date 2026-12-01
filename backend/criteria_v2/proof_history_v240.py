"""Proof-bound capture-time AI observations; no public endpoint or automatic backfill.

V1 numeric snapshots do not record their contributing rows. V2 stores only
private SHA256 contribution commitments plus the numeric aggregate and threshold.
A commitment is not a secret or an authorization; it is checked against live
released rows and their original immutable release. V249 also permits an
uninterrupted additive release chain with all original contributing proofs
still eligible today. Never serialize commitments.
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
MAX_RELEASE_WINDOWS = 64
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


def _release_windows(company, current):
    """Bounded uninterrupted additive chain, never cross a HOLD or replacement.

    Each prior release must be an exact subset of its immediate successor's
    immutable proof map. Removal, replacement, hold, malformed maps, or the
    scan boundary end the historical window. A later re-add cannot revive it.
    """
    from .models import CriteriaCompanyReleaseEvent
    events = list(CriteriaCompanyReleaseEvent.objects.filter(company=company)
                  .order_by('-created_at', '-pk')[:MAX_RELEASE_WINDOWS])
    if not events or events[0].pk != current.pk or events[0].approved_runs != current.approved_runs:
        return {}
    windows = {current.pk: (current, None)}
    newer = current
    for event in events[1:]:
        proofs = event.approved_runs
        if (event.decision != 'published' or not isinstance(proofs, dict) or not proofs
                or len(proofs) > 1000 or not isinstance(newer.approved_runs, dict)
                or any(not isinstance(key, str) or not key.isdecimal()
                       or not isinstance(digest, str) or not _HEX.fullmatch(digest)
                       or newer.approved_runs.get(key) != digest
                       for key, digest in proofs.items())):
            break
        windows[event.pk] = (event, newer.created_at)
        newer = event
    return windows


def _original_experience_ids(event, current_run_experiences):
    """Bind old contributors to the original approved run, not just its score.

    The current approved-run map must have exactly one run for the experience.
    A historical point cannot borrow a new experience with a matching number.
    """
    from collections import Counter
    multiplicity = Counter(current_run_experiences.values())
    return {current_run_experiences[key] for key in event.approved_runs
            if key in current_run_experiences
            and multiplicity[current_run_experiences[key]] == 1}


def validated_observations(company, *, kind='work', family=None):
    """Numeric-only historical reader with live revocation and no backfill.

    Current and earlier uninterrupted additive releases may contribute points
    only if all original scores, source rights, receipts and scope still pass.
    Dropped/replaced proofs and holds end the chain. V1 is never promoted.
    """
    from .models import CriteriaAnalysis, CriteriaPublicScoreSnapshot
    _validate_scope(kind, family)
    release, live = _live_rows(company, kind, family)
    if not release or not live:
        return []
    windows = _release_windows(company, release)
    if not windows:
        return []
    candidates = CriteriaPublicScoreSnapshot.objects.filter(
        company=company, release_event_id__in=windows, source_kind=kind,
        source='ai', family=family or '', schema_version=SCHEMA_V2
    ).order_by('-captured_at', '-pk')[:MAX_POINTS]
    points = []
    gap = False
    old_lookups = {}
    current_run_experiences = None
    now = timezone.now()
    for row in reversed(list(candidates)):
        data = row.data
        original, upper = windows[row.release_event_id]
        if (not proof_payload_valid(data, kind)
                or row.captured_at > now or row.captured_at < original.created_at
                or (upper is not None and row.captured_at >= upper)
                or row.fingerprint != proof_fingerprint(original.pk, kind, family, data)):
            gap = True
            continue
        if original.pk == release.pk:
            lookup = live
        else:
            if current_run_experiences is None:
                # Read only primary keys; never fetch or return private source text.
                current_run_experiences = {
                    str(pk): exp for pk, exp in CriteriaAnalysis.objects.filter(
                        pk__in=list(release.approved_runs), experience__company=company,
                        experience__source_kind=kind).values_list('pk','experience_id')
                }
            if original.pk not in old_lookups:
                allowed = _original_experience_ids(original, current_run_experiences)
                old_lookups[original.pk] = {
                    _commitment(original.pk, kind, family, value): value
                    for value in live.values() if value[0] in allowed
                }
            lookup = old_lookups[original.pk]
        if not all(token in lookup for token in data['commitments']):
            gap = True
            continue
        observed = [lookup[token] for token in data['commitments']]
        aggregate = _aggregate(kind, observed, data['threshold'])
        if aggregate != data['aggregate']:
            gap = True
            continue
        points.append({'captured_at':row.captured_at, 'break_before':gap, **aggregate})
        gap = False
    if points:
        fresh_release, fresh = _live_rows(company, kind, family)
        if (not fresh_release or fresh_release.pk != release.pk
                or fresh_release.approved_runs != release.approved_runs or fresh != live):
            return []
    return points
