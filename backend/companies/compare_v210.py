"""Public side-by-side comparison of at most three companies, released AI 6+6 only.

An absent score is not zero. No raw experiences or private checkpoint metadata.
Direct-user ratings remain separate and unavailable until identity-backed voting.
"""
from decimal import Decimal, ROUND_HALF_UP
from urllib.parse import urlencode

from django.core.paginator import Paginator
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_safe

from companies.models import Company
from companies.public_scorecard_v210 import public_scorecard
from companies.search_v210 import search_companies
from companies.sufficiency_ui_v244 import sufficiency_context
from criteria_v2.registry import axes_for
from experiences.job_families_v211 import JOB_FAMILIES, FAMILY_KEYS


MAX_COMPANIES = 3


def _url(*, selected=(), kind='work', family=None, q='', page=None):
    params = [('kind', kind)]
    params.extend(('c', pk) for pk in selected)
    if kind == 'work' and family:
        params.append(('family', family))
    if q:
        params.append(('q', q))
    if page is not None:
        params.append(('page', str(page)))
    return reverse('company-compare') + '?' + urlencode(params)


def _mean_scores(axes):
    scores = [Decimal(str(axis['score'])) for axis in axes if axis['score'] is not None]
    if not scores:
        return None
    return (sum(scores) / len(scores)).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)


@require_safe
def compare(request):
    kind = request.GET.get('kind', 'work')
    if kind not in ('work', 'interview'):
        return HttpResponseBadRequest('Invalid experience kind')
    family_values = request.GET.getlist('family')
    if len(family_values) > 1:
        return HttpResponseBadRequest('Repeated job-family selector')
    family = (family_values[0] if family_values else '') or None
    if family is not None and (kind != 'work' or family not in FAMILY_KEYS):
        return HttpResponseBadRequest('Invalid job-family scope')
    q = (request.GET.get('q') or '').strip()[:100]
    ids = request.GET.getlist('c')
    if len(ids) > MAX_COMPANIES or len(set(ids)) != len(ids) or any(
            not pk or len(pk) > 24 for pk in ids):
        return HttpResponseBadRequest('Select at most three distinct companies')
    existing = Company.objects.filter(pk__in=ids)
    by_id = {company.pk: company for company in existing}
    if len(by_id) != len(ids):
        raise Http404('Company not found')
    selected = [by_id[pk] for pk in ids]
    entries = []
    for company in selected:
        result = public_scorecard(company, kind, family=family)
        ai = result['sources']['ai']
        entries.append({
            'company': company,
            'ai': ai,
            'mean': _mean_scores(ai['axes']),
            'scored_axes': ai['scored_axes'],
            'remove_url': _url(selected=[other for other in ids if other != company.pk],
                               kind=kind, family=family, q=q),
        })
    rows = []
    for index, axis in enumerate(axes_for(kind)):
        cells = []
        for entry in entries:
            item = entry['ai']['axes'][index]
            cells.append({
                'score': item['score'], 'count': item['count'],
                'sufficiency': item['sufficiency'],
            })
        rows.append({'key': axis.key, 'label': axis.label,
                     'description': axis.description, 'cells': cells})
    candidates = search_companies(
        Company.objects.order_by('display_name', 'pk'), q
    ).exclude(pk__in=ids)
    page = Paginator(candidates, 15).get_page(request.GET.get('page'))
    options = [{
        'company': company,
        'add_url': _url(selected=[*ids, company.pk], kind=kind, family=family, q=q)
    } for company in page if len(ids) < MAX_COMPANIES]
    response = render(request, 'companies/compare_v210.html', {
        **sufficiency_context(),
        'mode': kind,
        'family': family,
        'family_options': JOB_FAMILIES if kind == 'work' else (),
        'family_label': dict(JOB_FAMILIES).get(family),
        'selected': entries,
        'rows': rows,
        'options': options,
        'search': q,
        'page': page,
        'choose_work_url': _url(selected=ids, kind='work', family=family, q=q),
        'choose_interview_url': _url(selected=ids, kind='interview', q=q),
        'previous_url': (_url(selected=ids, kind=kind, family=family, q=q,
                              page=page.previous_page_number()) if page.has_previous() else None),
        'next_url': (_url(selected=ids, kind=kind, family=family, q=q,
                          page=page.next_page_number()) if page.has_next() else None),
        'has_slots': len(ids) < MAX_COMPANIES,
    })
    # A published release can be revoked; never cache public comparisons.
    response['Cache-Control'] = 'private, no-store, max-age=0'
    response['X-Robots-Tag'] = 'noindex, noarchive'
    response['Referrer-Policy'] = 'no-referrer'
    return response
