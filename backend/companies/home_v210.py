"""Staff-only next homepage preview. Supplied design; real public-releasable data only.

No mocks, no on-demand AI, no private checkpoint reads and no public cutover.
This intentionally keeps the existing proven directory and homepage in place.
"""
import math
import os
from decimal import Decimal, ROUND_HALF_UP

from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_safe
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from .homepage_preview_v219 import (
    apply_homepage_headers, authorize_home_preview,
)
from .public_scorecard_v210 import blank_source
from .discovery_v211 import InvalidDiscoveryFilter, discovery_context
from .sufficiency_ui_v244 import sufficiency_context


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
    return render_design(request, private=True)


@never_cache
@require_safe
def public_design(request):
    from .public_design_v236 import public_design_enabled
    if not public_design_enabled():
        raise Http404('Public design disabled')
    return render_design(request, private=False)


def render_design(request, *, private):
    try:
        context = discovery_context(request, map_only=not private)
    except InvalidDiscoveryFilter as error:
        if private:
            return HttpResponseBadRequest(str(error))
        # A bounded live scan may decline an overly broad filter. Never show
        # incomplete results as complete; offer a real link to restart.
        return apply_homepage_headers(render(request, 'companies/discovery_unavailable_v236.html', status=400), private=False)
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
    context.update(sufficiency_context())
    context.update({'cards': cards, 'private_preview': private,
                    'home_action': reverse('home-v210-preview' if private else 'company-index'),
                    'profile_preview_enabled': private and os.environ.get('JOBIEW_COMPANY_V210_PREVIEW_ENABLED', '0') == '1'})
    if not private:
        from .map_visibility_v232 import verified_company_locations
        ids = [card['company'].pk for card in cards]
        locations = {pk: [float(lon), float(lat)] for pk, lon, lat in
                     verified_company_locations().filter(company_id__in=ids)
                     .values_list('company_id', 'longitude', 'latitude')}
        if set(ids) != set(locations):
            # A location was revoked between eligibility and serialization.
            return apply_homepage_headers(render(
                request, 'companies/discovery_unavailable_v236.html', status=409),
                private=False)
        context['discovery_payload'] = {
            'mode': context['mode'],
            'cards': [{'id': str(card['company'].pk),
                       'name': card['company'].display_name,
                       'coordinates': locations[card['company'].pk],
                       'average': card['average'],
                       'ai': {'coverage_count': card['ai']['coverage_count'],
                              'axes': [{k: axis[k] for k in ('label', 'score', 'count', 'sufficiency')}
                                       for axis in card['ai']['axes']]}}
                      for card in cards],
        }
    response = render(request, 'companies/home_v210.html' if private else
                      'companies/home_reference_v252.html', context)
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
    return apply_homepage_headers(response, private=private)
