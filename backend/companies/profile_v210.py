"""Staff-only company-page design preview; public-release-only six-axis data."""
import math
import os

from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views.decorators.http import require_safe
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from companies.models import Company
from companies.views import _public_experience_queryset
from companies.homepage_preview_v219 import authorize_home_preview, apply_homepage_headers
from companies.home_v210 import _numeric_average
from companies.public_scorecard_v210 import public_scorecard
from companies.map_visibility_v232 import verified_company_locations
from companies.staff_history_v222 import staff_observed_history
from companies.proof_chart_history_v241 import proof_chart_history, public_history_enabled
from companies.sufficiency_ui_v244 import sufficiency_context
from criteria_v2.registry import axes_for
from experiences.job_families_v211 import JOB_FAMILIES, FAMILY_KEYS, current_family_experience_ids
from experiences.job_family_coverage_v220 import audited_family_coverage


def _radar_geometry(axes):
    """Use ordered, release-gated scorecard axes; connect only adjacent data."""
    vertices = []
    for index, axis in enumerate(axes):
        angle = math.radians(-90 + 60 * index)
        def xy(radius):
            return (round(80 + math.cos(angle) * radius, 2),
                    round(80 + math.sin(angle) * radius, 2))
        outer_x, outer_y = xy(55)
        missing_x, missing_y = xy(38.5)
        point = None
        if axis['score'] is not None and axis['count'] > 0:
            x, y = xy(55 * axis['score'] / 10)
            point = {**axis, 'x': x, 'y': y,
                     'color': '#168c91' if axis['sufficiency'] == 'sufficient' else '#d99a37'}
        vertices.append({'outer_x': outer_x, 'outer_y': outer_y,
                         'missing_x': missing_x, 'missing_y': missing_y,
                         'point': point, 'label': axis['label']})
    edges = []
    for i, vertex in enumerate(vertices):
        a, b = vertex['point'], vertices[(i + 1) % len(vertices)]['point']
        if a is not None and b is not None:
            edges.append({'a': a, 'b': b, 'index': i})
    return vertices, edges


def _scope(company, kind, count, *, family=None):
    public = public_scorecard(company, kind, family=family)
    ai = public['sources']['ai']
    vertices, edges = _radar_geometry(ai['axes'])
    by_key = {a.key: a for a in axes_for(kind)}
    axes = [{**axis, 'description': by_key[axis['key']].description}
            for axis in ai['axes']]
    return {
        'kind': kind, 'count': count,
        # Distinct contributing experiences, NOT a sum of six axis counts.
        'used_count': ai['coverage_count'] if ai['available'] else 0,
        'partial_axes': sum(a['sufficiency'] == 'partial' for a in axes),
        'missing_axes': sum(a['sufficiency'] == 'insufficient' for a in axes),
        'label': 'تجربه کاری' if kind == 'work' else 'تجربه مصاحبه',
        'ai': ai, 'axes': axes, 'average': _numeric_average(ai['axes']),
        'vertices': vertices, 'edges': edges,
        'users': public['sources']['users'],
    }


@never_cache
@require_GET
def preview(request, pk):
    if os.environ.get('JOBIEW_COMPANY_V210_PREVIEW_ENABLED', '0') != '1':
        raise Http404('Next company profile preview disabled')
    authorize_home_preview(request)
    return render_design(request, pk, private=True)


@require_safe
def company_detail_or_design(request, pk):
    from .public_design_v236 import public_design_enabled
    from .views import detail
    # Preserve the existing archive tabs and explicit legacy view. Do not
    # redirect or silently lose the currently public source navigation.
    if not public_design_enabled() or 'tab' in request.GET:
        return detail(request, pk)
    return render_design(request, pk, private=False)


def render_design(request, pk, *, private):
    family_values = request.GET.getlist('family')
    if len(family_values) > 1:
        return HttpResponseBadRequest('Repeated work-family selector')
    family = (family_values[0] if family_values else '') or None
    if family is not None and family not in FAMILY_KEYS:
        return HttpResponseBadRequest('Unknown work-family selector')
    company = get_object_or_404(Company, pk=pk)
    qs = _public_experience_queryset(company)
    work_qs = qs.filter(source_kind='work')
    all_work_count = work_qs.count()
    family_coverage = audited_family_coverage(company=company)
    family_counts = family_coverage['listable_metadata_by_family']
    if family is not None:
        ids = current_family_experience_ids(company, family)
        work_qs = work_qs.filter(pk__in=ids)
    work = _scope(company, 'work', work_qs.count(), family=family)
    interview = _scope(company, 'interview', qs.filter(source_kind='interview').count())
    # Legacy snapshots remain available only for an explicit staff diagnostic;
    # normal staff and public candidate never treat v1 as proven history.
    legacy_history = private and os.environ.get('JOBIEW_STAFF_LEGACY_HISTORY_V241_ENABLED', '0') == '1'
    show_history = private or public_history_enabled()
    if legacy_history:
        observed_history = staff_observed_history(company, family=family)
    elif show_history:
        observed_history = proof_chart_history(company, family=family)
    else:
        observed_history = {'work': {'points': []}, 'interview': {'points': []}}
    # Keep source-specific history inside its matching work/interview panel.
    work['history'] = observed_history['work']
    interview['history'] = observed_history['interview']
    # Existing public-map verification gates, not free-form source addresses.
    verified_location = verified_company_locations().filter(company=company).first()
    response = render(request, 'companies/profile_v210.html', {
        **sufficiency_context(),
        'company': company, 'work': work, 'interview': interview, 'all_work_count': all_work_count,
        'scopes': (work, interview),
        'verified_location': verified_location,
        'family_options': [(key, label, family_counts[key]) for key, label in JOB_FAMILIES],
        'has_reviewed_families': any(family_counts.values()),
        'has_history_points': bool(work['history']['points'] or interview['history']['points']),
        'selected_family': family,
        'observed_history': observed_history,
        'show_history': show_history,
        'legacy_history': legacy_history,
        'private_preview': private,
        'profile_action': reverse('company-v210-preview' if private else 'company-detail', args=[company.pk]),
        'home_preview_enabled': private and os.environ.get('JOBIEW_HOME_V210_PREVIEW_ENABLED', '0') == '1',
        'vote_preview_enabled': private and os.environ.get('JOBIEW_VOTE_V216_PREVIEW_ENABLED', '0') == '1',
    })
    return apply_homepage_headers(response, private=private)
