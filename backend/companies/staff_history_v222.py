"""Private/staff preview of observed public AI snapshots, never a public timeline.

Rechecks the CURRENT release, rights and available kind/family before exposing
even numeric historical points. Only current-release rows with valid schema
and SHA256 fingerprints are accepted. No dates are inferred from experiences.
Older releases are deliberately omitted (including after a hold/republish).
"""
from decimal import Decimal, ROUND_HALF_UP

from criteria_v2.models import CriteriaPublicScoreSnapshot
from criteria_v2.publication_state_v231 import company_publication_state
from criteria_v2.public_snapshot_v212 import (
    SCHEMA, snapshot_fingerprint, snapshot_payload_is_valid,
)
from criteria_v2.registry import axes_for
from experiences.job_families_v211 import FAMILY_KEYS

from .public_scorecard_v210 import public_scorecard


MAX_HISTORY_POINTS_PER_KIND = 24


def _blank_scope(kind):
    return {
        'kind': kind,
        'axis_labels': [axis.label for axis in axes_for(kind)],
        'points': [],
    }


def staff_observed_history(company, *, family=None):
    """Data for a *separately gated staff view*, not a public serializer."""
    if family is not None and family not in FAMILY_KEYS:
        raise ValueError('Unrecognized work family')
    output = {kind: _blank_scope(kind) for kind in ('work', 'interview')}
    state = company_publication_state(company)
    if not state.get('visible_now'):
        return output
    release = state.get('release')
    if release is None or release.decision != 'published':
        return output

    for kind in ('work', 'interview'):
        current = state['visible'].get(kind)
        if not current or not current.get('has_scores'):
            continue
        # A global company approval does not authorize the selected team.
        if kind == 'work' and family is not None:
            selected = public_scorecard(company, kind, family=family)['sources']['ai']
            if not selected['available']:
                continue
        selected_family = family if kind == 'work' and family else ''
        candidates = list(CriteriaPublicScoreSnapshot.objects.filter(
            company=company, release_event=release, source_kind=kind,
            source='ai', family=selected_family, schema_version=SCHEMA,
        ).order_by('-captured_at', '-pk')[:MAX_HISTORY_POINTS_PER_KIND])
        for point in reversed(candidates):
            data = point.data
            if not snapshot_payload_is_valid(data, kind):
                continue
            if point.fingerprint != snapshot_fingerprint(
                    release.pk, kind, selected_family, data):
                continue
            scores = [Decimal(str(row['score'])) for row in data['axes']
                      if row['score'] is not None]
            if not scores:
                continue
            average = float((sum(scores)/len(scores)).quantize(
                Decimal('0.1'), rounding=ROUND_HALF_UP))
            output[kind]['points'].append({
                'captured_at': point.captured_at,
                'average': average,
                'coverage_count': data['coverage_count'],
                'axes': [{
                    'label': official.label,
                    'score': axis['score'], 'count': axis['count'],
                    'sufficiency': axis['sufficiency'],
                } for official, axis in zip(axes_for(kind), data['axes'])],
            })
    return output
