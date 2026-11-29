"""Staff-only visual rehearsal for 6+6 *direct ratings*.

This page is a closed, GET-only design preview and NEVER saves, transmits,
pre-populates or claims to receive any vote. Activation requires the later
provider-specific verified identity integration and a separately reviewed POST.
"""
import os
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from companies.homepage_preview_v219 import (
    apply_homepage_headers, authorize_home_preview,
)
from companies.models import Company
from criteria_v2.registry import axes_for
from experiences.job_families_v211 import JOB_FAMILIES, FAMILY_KEYS


@never_cache
@require_GET
def vote_form_preview(request, pk):
    if os.environ.get('JOBIEW_VOTE_V216_PREVIEW_ENABLED', '0') != '1':
        raise Http404('Direct vote preview disabled')
    # Reuse existing staff+HTTPS+separate-staging host policy; never enable
    # this through the public direct vote write flag.
    authorize_home_preview(request)
    kind_values = request.GET.getlist('kind')
    family_values = request.GET.getlist('family')
    if len(kind_values) > 1 or len(family_values) > 1:
        return HttpResponseBadRequest('Repeated preview selector')
    kind = kind_values[0] if kind_values else 'work'
    family = family_values[0] if family_values else ''
    if kind not in ('work', 'interview') or (
            family and (kind != 'work' or family not in FAMILY_KEYS)):
        return HttpResponseBadRequest('Invalid preview scope')
    company = get_object_or_404(Company, pk=pk)
    response = render(request, 'voting/preview_v216.html', {
        'company': company,
        'kind': kind, 'family': family,
        'families': JOB_FAMILIES if kind == 'work' else (),
        'axes': axes_for(kind),
        'score_options': range(1, 11),
    })
    return apply_homepage_headers(response, private=True)
