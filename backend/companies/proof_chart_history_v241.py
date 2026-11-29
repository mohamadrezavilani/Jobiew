"""Shared, numeric-only proof history chart DTO; no legacy promotion."""
import os
from decimal import Decimal, ROUND_HALF_UP
from criteria_v2.registry import axes_for
from criteria_v2.proof_history_v240 import validated_observations
from criteria_v2.publication_state_v231 import release_flags_enabled


def public_history_enabled():
    from .public_design_v236 import public_design_enabled
    return (os.environ.get('JOBIEW_PUBLIC_PROOF_HISTORY_V241_ENABLED', '0') == '1'
            and public_design_enabled() and release_flags_enabled())


def proof_chart_history(company, *, family=None):
    output = {}
    for kind in ('work', 'interview'):
        axes = axes_for(kind)
        points = []
        for row in validated_observations(company, kind=kind,
                                            family=family if kind == 'work' else None):
            scores = [Decimal(str(a['score'])) for a in row['axes'] if a['score'] is not None]
            if not scores:
                continue
            points.append({
                'captured_at': row['captured_at'],
                'break_before': bool(row.get('break_before', False)),
                'coverage_count': row['coverage_count'],
                'average': float((sum(scores)/len(scores)).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)),
                'axes': [{'label': official.label, 'score': a['score'],
                          'count': a['count'], 'sufficiency': a['sufficiency']}
                         for official, a in zip(axes, row['axes'])],
            })
        output[kind] = {'kind': kind, 'axis_labels': [a.label for a in axes], 'points': points}
    return output
