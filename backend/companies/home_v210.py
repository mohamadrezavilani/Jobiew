"""Staff-only next homepage preview. Supplied design; real public-releasable data only.

No mocks, no on-demand AI, no private checkpoint reads and no public cutover.
This intentionally keeps the existing proven directory and homepage in place.
"""
import math
import os
from decimal import Decimal, ROUND_HALF_UP

from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from .homepage_preview_v219 import (
    apply_homepage_headers, authorize_home_preview,
)
from .public_scorecard_v210 import blank_source
from .discovery_v211 import InvalidDiscoveryFilter, discovery_context


def _numeric_average(axes):
    scored = [Decimal(str(row['score'])) for row in axes if row['score'] is not None]
    if not scored:
        return None
    return float((sum(scored) / len(scored)).quantize(
        Decimal('0.1'), rounding=ROUND_HALF_UP))


def _hexagon(ai):
    """Graph only observed axes. Missing vertices are NEVER filled as zeros."""
    points = []
    for i, axis in enumerate(ai['axes']):
        score = axis['score']
        if score is None:
            continue
        theta = math.radians(-90 + 60 * i)
        points.append({
            'x': round(80 + math.cos(theta) * 55 * score / 10, 2),
            'y': round(80 + math.sin(theta) * 55 * score / 10, 2),
            'sufficiency': axis['sufficiency'],
            'label': axis['label'],
            'score': score,
        })
    polygon = (' '.join(f"{p['x']},{p['y']}" for p in points)
               if ai['full_coverage'] else '')
    return polygon, points


@never_cache
@require_GET
def preview(request):
    if os.environ.get('JOBIEW_HOME_V210_PREVIEW_ENABLED', '0') != '1':
        raise Http404('New homepage preview disabled')
    # Reuse all pre-existing staging-host, HTTPS and staff permission gates.
    authorize_home_preview(request)
    try:
        context = discovery_context(request)
    except InvalidDiscoveryFilter as error:
        return HttpResponseBadRequest(str(error))
    cards = []
    for company in context['page'].object_list:
        # discovery_context already verified all current eligible AI scores:
        # either globally for an advanced filter, or only the visible page.
        # A company absent from that set is deliberately scoreless here.
        # Never rescan a 'none' filter or revocable published source merely
        # because the card renderer needs a placeholder.
        approved = context['scorecards'].get(company.pk)
        ai = approved['sources']['ai'] if approved else blank_source(context['mode'])
        polygon, points = _hexagon(ai)
        cards.append({
            'company': company,
            'ai': ai,
            'average': _numeric_average(ai['axes']),
            'polygon': polygon,
            'points': points,
        })
    context.update({'cards': cards,
                    'profile_preview_enabled': os.environ.get('JOBIEW_COMPANY_V210_PREVIEW_ENABLED', '0') == '1'})
    response = render(request, 'companies/home_v210.html', context)
    generation = context.get('projection_generation')
    if generation is not None:
        # A separate rights/hold write may land while building the response.
        # Recheck *after* rendering, immediately before handing it to Django.
        from .discovery_index_v229 import (
            StaleDiscoveryIndex, verify_index_generation,
        )
        try:
            verify_index_generation(generation)
        except StaleDiscoveryIndex:
            return HttpResponseBadRequest('Indexed results changed; retry')
    return apply_homepage_headers(response, private=True)
