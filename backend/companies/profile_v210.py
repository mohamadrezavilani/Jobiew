"""Staff-only company-page design preview; public-release-only six-axis data."""
import os

from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from companies.models import Company
from companies.views import _public_experience_queryset
from companies.homepage_preview_v219 import authorize_home_preview, apply_homepage_headers
from companies.home_v210 import _hexagon, _numeric_average
from companies.public_scorecard_v210 import public_scorecard
from companies.map_visibility_v232 import verified_company_locations
from companies.staff_history_v222 import staff_observed_history
from criteria_v2.registry import axes_for
from experiences.job_families_v211 import JOB_FAMILIES, FAMILY_KEYS, current_family_experience_ids


def _scope(company, kind, count, *, family=None):
    public = public_scorecard(company, kind, family=family)
    ai = public['sources']['ai']
    polygon, dots = _hexagon(ai)
    by_key = {a.key: a for a in axes_for(kind)}
    axes = [{**axis, 'description': by_key[axis['key']].description}
            for axis in ai['axes']]
    return {
        'kind': kind, 'count': count,
        'label': 'تجربه کاری' if kind == 'work' else 'تجربه مصاحبه',
        'ai': ai, 'axes': axes, 'average': _numeric_average(ai['axes']),
        'polygon': polygon, 'points': dots,
        'users': public['sources']['users'],
    }


@never_cache
@require_GET
def preview(request, pk):
    if os.environ.get('JOBIEW_COMPANY_V210_PREVIEW_ENABLED', '0') != '1':
        raise Http404('Next company profile preview disabled')
    authorize_home_preview(request)
    family_values = request.GET.getlist('family')
    if len(family_values) > 1:
        return HttpResponseBadRequest('Repeated work-family selector')
    family = (family_values[0] if family_values else '') or None
    if family is not None and family not in FAMILY_KEYS:
        return HttpResponseBadRequest('Unknown work-family selector')
    company = get_object_or_404(Company, pk=pk)
    qs = _public_experience_queryset(company)
    work_qs = qs.filter(source_kind='work')
    if family is not None:
        ids = current_family_experience_ids(company, family)
        work_qs = work_qs.filter(pk__in=ids)
    work = _scope(company, 'work', work_qs.count(), family=family)
    interview = _scope(company, 'interview', qs.filter(source_kind='interview').count())
    observed_history = staff_observed_history(company, family=family)
    # Keep source-specific history inside its matching work/interview panel.
    work['history'] = observed_history['work']
    interview['history'] = observed_history['interview']
    # Existing public-map verification gates, not free-form source addresses.
    verified_location = verified_company_locations().filter(company=company).first()
    response = render(request, 'companies/profile_v210.html', {
        'company': company, 'work': work, 'interview': interview,
        'scopes': (work, interview),
        'verified_location': verified_location,
        'family_options': JOB_FAMILIES,
        'selected_family': family,
        'observed_history': observed_history,
    })
    return apply_homepage_headers(response, private=True)
