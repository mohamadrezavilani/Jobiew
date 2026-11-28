"""Public 6+6 scorecard contract for the next Jobiew home and company pages.

Only use the existing release-gated publication read model. This module never
queries unpublished CriteriaAnalysis, raw source bodies, or direct-vote identities.
Users' scores remain unavailable until identity-verified voting is implemented.
"""
import math

from django.views.decorators.http import require_safe
from criteria_v2.registry import axes_for
from criteria_v2.sufficiency_contract_v208 import MIN_SUFFICIENT_EXPERIENCES


def _number(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        return None
    if not 1 <= value <= 10:
        return None
    return round(float(value), 1)


def _axis(kind, official, supplied=None, *, threshold=MIN_SUFFICIENT_EXPERIENCES):
    """Only return fixed registry labels and safe aggregate numbers."""
    supplied = supplied or {}
    count = supplied.get('dimension_experience_count', 0)
    if type(count) is not int or count < 0:
        count = 0
    score = _number(supplied.get('score'))
    if not count or score is None:
        count, score, state = 0, None, 'insufficient'
    else:
        state = 'sufficient' if count >= threshold else 'partial'
    return {
        'key': official.key,
        'label': official.label,
        'score': score,
        'count': count,
        'sufficiency': state,
    }


def blank_source(kind):
    """Unknown is null (not zero); do not claim that 0 people were verified."""
    axes = [_axis(kind, official) for official in axes_for(kind)]
    return {
        'available': False,
        'coverage_count': 0,
        'scored_axes': 0,
        'full_coverage': False,
        'all_sufficient': False,
        'axes': axes,
    }


def approved_ai_source(kind, summary):
    """Summarize exactly the six axes of an already publicly released scope.

    `summary` must come exclusively from publication_state.company_publication_state.
    Never use this serializer on a private checkpoint or a Claude comparison.
    """
    if not isinstance(summary, dict) or not summary.get('has_scores'):
        return blank_source(kind)
    scope = summary.get('scope')
    if not isinstance(scope, dict) or scope.get('source_kind') != kind:
        return blank_source(kind)
    inputs = scope.get('axes')
    expected = axes_for(kind)
    if not isinstance(inputs, list) or len(inputs) != len(expected):
        return blank_source(kind)
    if {row.get('key') for row in inputs if isinstance(row, dict)} != {ax.key for ax in expected}:
        return blank_source(kind)
    lookup = {row['key']: row for row in inputs}
    threshold = scope.get('min_sufficient_experiences', MIN_SUFFICIENT_EXPERIENCES)
    if type(threshold) is not int or not 2 <= threshold <= 1000:
        return blank_source(kind)
    axes = [_axis(kind, axis, lookup[axis.key], threshold=threshold) for axis in expected]
    evaluated = [item for item in axes if item['score'] is not None]
    distinct_coverage = scope.get('used_experience_count', 0)
    if type(distinct_coverage) is not int or distinct_coverage < 0:
        distinct_coverage = 0
    return {
        'available': bool(evaluated),
        'coverage_count': distinct_coverage,
        'scored_axes': len(evaluated),
        'full_coverage': len(evaluated) == len(expected),
        'all_sufficient': all(item['sufficiency'] == 'sufficient' for item in axes),
        'axes': axes,
    }


def public_scorecard(company, kind, *, family=None):
    """Read only released scores; optional work family must be reviewed & current.

    Selecting a family never filters a global mean. It rebuilds the scope using
    only released per-experience rows pinned to that family.
    """
    from criteria_v2.publication_state_v231 import company_publication_state
    axes_for(kind)  # fail closed on invalid kinds
    if family is not None:
        from experiences.job_families_v211 import FAMILY_KEYS
        if kind != 'work' or family not in FAMILY_KEYS:
            raise ValueError('Job-family filter is supported only for work.')
        from .family_scorecard_v211 import published_family_summary
        summary = published_family_summary(company, family)
    else:
        state = company_publication_state(company)
        summary = (state['visible'].get(kind) if state.get('visible_now') else None)
    return {
        'company_id': company.pk,
        'kind': kind,
        'job_family': family,
        'sources': {
            'ai': approved_ai_source(kind, summary),
            'users': blank_source(kind),
        },
        'user_voting_available': False,
    }


def source_matches(source, kind, minimums, *, coverage='all'):
    """Every active axis condition must pass in the SAME source.

    `minimums`: {official axis key: required minimum integer 1..10}.
    Nonexistent axes or invalid thresholds are rejected rather than ignored.
    """
    expected = {axis.key for axis in axes_for(kind)}
    if not isinstance(minimums, dict) or not set(minimums).issubset(expected):
        raise ValueError('Unknown or invalid dimension filters')
    if any(type(v) is not int or not 1 <= v <= 10 for v in minimums.values()):
        raise ValueError('Dimension filters must be integers from 1 to 10')
    if coverage not in ('all', 'sufficient', 'partial', 'none'):
        raise ValueError('Unknown coverage filter')
    if not source or not source.get('available'):
        return False
    dimensions = source.get('axes')
    if not isinstance(dimensions, list) or len(dimensions) != len(expected):
        return False
    rows = {d.get('key'): d for d in dimensions if isinstance(d, dict)}
    if set(rows) != expected:
        return False
    if not all(_number(rows[k].get('score')) is not None
               and _number(rows[k]['score']) >= v for k, v in minimums.items()):
        return False
    scored = [row for row in rows.values() if _number(row.get('score')) is not None]
    if coverage == 'sufficient':
        return len(scored) == 6 and all(row.get('sufficiency') == 'sufficient'
                                        for row in rows.values())
    if coverage == 'partial':
        return bool(scored) and (len(scored) < 6 or
                                 any(row.get('sufficiency') != 'sufficient'
                                     for row in rows.values()))
    if coverage == 'none':
        return not scored
    return True


def company_matches(scorecard, minimums, *, coverage='all'):
    """AI and users are separate; mixing partial satisfaction is forbidden."""
    if coverage == 'none':
        # Unreleased/absent sources must not become fictitious zero-score votes.
        return not minimums and not any(
            source.get('available') for source in scorecard['sources'].values()
        )
    if not minimums and coverage == 'all':
        return True  # directory still lists companies that lack released scores
    return any(
        source_matches(source, scorecard['kind'], minimums, coverage=coverage)
        for source in scorecard['sources'].values()
    )


@require_safe
def public_scorecard_api(request, pk):
    """Public, read-only JSON for one company, with no private evidence fields."""
    from django.http import JsonResponse
    from django.shortcuts import get_object_or_404
    from companies.models import Company

    kind = request.GET.get('kind', 'work')
    if kind not in ('work', 'interview'):
        return JsonResponse({'error': 'invalid_kind'}, status=400)
    family = (request.GET.get('family') or '').strip() or None
    from experiences.job_families_v211 import FAMILY_KEYS
    if family is not None and (kind != 'work' or family not in FAMILY_KEYS):
        return JsonResponse({'error': 'invalid_job_family'}, status=400)
    company = get_object_or_404(Company, pk=pk)
    output = public_scorecard(company, kind, family=family)
    response = JsonResponse(output, json_dumps_params={'ensure_ascii': False})
    # A release may be revoked between requests; do not cache an old verdict.
    response['Cache-Control'] = 'private, no-store, max-age=0'
    response['X-Robots-Tag'] = 'noindex, noarchive'
    response['Referrer-Policy'] = 'no-referrer'
    return response
