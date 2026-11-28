"""Capture-only, immutable *current public* AI score snapshots.

This deliberately has NO public history endpoint. Historical public visibility
requires revalidation of each point's rights and release, not just the current
company verdict. Never invent backdated data from import or publication dates.
"""
import hashlib
import json
import math
from django.db import transaction

from .registry import axes_for
from companies.public_scorecard_v210 import public_scorecard
from .publication_state_v231 import company_publication_state


SCHEMA = 'public_six_snapshot_v1'


def snapshot_payload_is_valid(data, kind):
    if not isinstance(data, dict) or set(data) != {'axes', 'coverage_count'}:
        return False
    coverage = data['coverage_count']
    if type(coverage) is not int or coverage < 1:
        return False
    expected = [axis.key for axis in axes_for(kind)]
    rows = data['axes']
    if not isinstance(rows, list) or len(rows) != 6:
        return False
    if any(not isinstance(row, dict) or set(row) != {'key', 'score', 'count', 'sufficiency'}
           for row in rows):
        return False
    if [row['key'] for row in rows] != expected:
        return False
    for row in rows:
        score, count, status = row['score'], row['count'], row['sufficiency']
        if type(count) is not int or not 0 <= count <= coverage:
            return False
        if count == 0:
            if score is not None or status != 'insufficient':
                return False
        elif (type(score) not in (int, float) or not math.isfinite(score)
              or not 1 <= score <= 10 or status not in ('partial', 'sufficient')):
            return False
    return any(row['score'] is not None for row in rows)


def snapshot_fingerprint(release_pk, kind, family, data):
    """Include the immutable release ID; republishing is a new real event."""
    message = {
        'schema': SCHEMA, 'release_id': release_pk,
        'kind': kind, 'source': 'ai', 'family': family or '', 'data': data,
    }
    return hashlib.sha256(json.dumps(message, ensure_ascii=False,
        sort_keys=True, separators=(',', ':')).encode('utf8')).hexdigest()


def make_safe_payload(public_source):
    if not isinstance(public_source, dict) or not public_source.get('available'):
        return None
    data = {
        'coverage_count': public_source['coverage_count'],
        'axes': [
            {'key': row['key'], 'score': row['score'], 'count': row['count'],
             'sufficiency': row['sufficiency']}
            for row in public_source['axes']
        ],
    }
    return data


def capture_current_ai_snapshot(company, *, kind='work', family=None, apply=False):
    """Return capture eligibility and optionally append one real-time snapshot.

    When apply is false, absolutely no DB writes. Transactionally serializes
    per-company captures and rechecks every live release/rights gate after lock.
    """
    from companies.models import Company
    from .models import CriteriaPublicScoreSnapshot
    from experiences.job_families_v211 import FAMILY_KEYS
    if kind not in ('work', 'interview'):
        raise ValueError('Invalid source kind')
    if family is not None and (kind != 'work' or family not in FAMILY_KEYS):
        raise ValueError('Invalid work-family scope')
    with transaction.atomic():
        if apply:
            company = Company.objects.select_for_update().get(pk=company.pk)
        state = company_publication_state(company)
        release = state.get('release')
        if not state.get('visible_now') or release is None or release.decision != 'published':
            return {'eligible': False, 'created': False, 'reason': 'not_published'}
        source = public_scorecard(company, kind, family=family)['sources']['ai']
        payload = make_safe_payload(source)
        if payload is None or not snapshot_payload_is_valid(payload, kind):
            return {'eligible': False, 'created': False, 'reason': 'no_released_scores'}
        fingerprint = snapshot_fingerprint(release.pk, kind, family, payload)
        previous = (CriteriaPublicScoreSnapshot.objects.filter(
            company=company, kind__isnull=True) if False else
            CriteriaPublicScoreSnapshot.objects.filter(
                company=company, source_kind=kind, source='ai',
                family=family or '')
            .order_by('-captured_at', '-pk').first())
        if previous is not None and previous.fingerprint == fingerprint:
            return {'eligible': True, 'created': False,
                    'reason': 'already_current', 'snapshot_id': previous.pk}
        if not apply:
            return {'eligible': True, 'created': False,
                    'reason': 'dry_run_would_insert'}
        snap = CriteriaPublicScoreSnapshot.objects.create(
            company=company, release_event=release, source_kind=kind, source='ai',
            family=family or '', schema_version=SCHEMA,
            data=payload, fingerprint=fingerprint,
        )
        return {'eligible': True, 'created': True,
                'reason': 'captured_now', 'snapshot_id': snap.pk}
