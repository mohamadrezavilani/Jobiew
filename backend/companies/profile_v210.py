"""Staff-only company-page design preview; public-release-only six-axis data."""
import os

from django.http import Http404
from django.shortcuts import get_object_or_404, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from companies.models import Company
from companies.views import _public_experience_queryset
from companies.homepage_preview_v219 import authorize_home_preview, apply_homepage_headers
from companies.home_v210 import _hexagon, _numeric_average
from companies.public_scorecard_v210 import public_scorecard
from locations.models import CompanyLocation
from companies.map_visibility_v232 import verified_company_locations
from criteria_v2.registry import axes_for


def _scope(company, kind, count):
    public = public_scorecard(company, kind)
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
    company = get_object_or_404(Company, pk=pk)
    qs = _public_experience_queryset(company)
    work = _scope(company, 'work', qs.filter(source_kind='work').count())
    interview = _scope(company, 'interview', qs.filter(source_kind='interview').count())
    # Existing public-map verification gates, not free-form source addresses.
    verified_location = verified_company_locations().filter(company=company).first()
    response = render(request, 'companies/profile_v210.html', {
        'company': company, 'work': work, 'interview': interview,
        'verified_location': verified_location,
    })
    return apply_homepage_headers(response, private=True)
