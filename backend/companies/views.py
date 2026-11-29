"""Public read-only views. No source bodies and no unapproved scores are exposed."""
from django.core.paginator import Paginator
from django.db.models import Q
from urllib.parse import urlsplit
import re
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_safe
from .models import Company
from .search_v210 import search_companies
from criteria_v2.views import framework_context as dual_framework_context


def index(request):
    qs=Company.objects.order_by('display_name','id')
    q=request.GET.get('q','').strip()[:100]
    if q:qs=search_companies(qs,q)
    page=Paginator(qs,30).get_page(request.GET.get('page'))
    return render(request,'companies/index.html',{'page':page,'q':q})



def _public_experience_queryset(company):
    """Public metadata from external posts; not Jobiew testimonials.

    Reject explicit legal blocks, bad attribution, duplicates and non-web
    links. Keeping original provenance does *not* grant republication rights.
    """
    from experiences.models import PublicExperience
    return (PublicExperience.objects.filter(company=company)
            .exclude(copyright_review='blocked')
            .exclude(company_attribution_status='rejected')
            .exclude(independence_status='duplicate')
            .filter(Q(source_url__startswith='https://') | Q(source_url__startswith='http://')))


def _safe_source_url(value):
    """Only public http(s) links are rendered as outbound URLs."""
    try:
        url = urlsplit(value)
        if url.scheme.lower() in ('http', 'https') and url.hostname and not url.username and not url.password:
            return value
    except (ValueError, TypeError):
        pass
    return None


def _public_job_title(value):
    """Do not expose obvious personal contact details in scraped role labels."""
    role = (value or '').strip()
    if (not role or len(role) > 100 or re.search(r'\b[^\s@]+@[^\s@]+\.[^\s@]+\b', role)
            or re.search(r'(?:\+?\d[\s()\-]*){10,}', role)
            or re.search(r'https?://|www\.', role, flags=re.I)):
        return 'عنوان شغلی ثبت نشده'
    return role


def detail(request, pk):
    c = get_object_or_404(Company, pk=pk)
    # Historical five_v1 AI assessments are not used anywhere in current public output.
    tab = request.GET.get('tab', 'ai')
    if tab not in ('ai', 'work', 'interview'):
        tab = 'ai'

    available = _public_experience_queryset(c)
    work_count = available.filter(source_kind='work').count()
    interview_count = available.filter(source_kind='interview').count()
    context = {'company': c, 'active_tab': tab,
               'work_count': work_count, 'interview_count': interview_count}

    if tab in ('work', 'interview'):
        term = request.GET.get('q', '').strip()[:100]
        experiences = available.filter(source_kind=tab)
        if term:
            # Do not allow a public search oracle over private imported titles.
            experiences = experiences.filter(job_title__icontains=term)
        # Import order is deterministic; the source Jalali date is not sortable.
        experiences = experiences.order_by('-imported_at', '-pk').values(
            'id', 'job_title', 'published_jalali', 'source_url', 'source_site')
        page_obj = Paginator(experiences, 12).get_page(request.GET.get('page'))
        public_cards = [
            {'id': row['id'], 'job_title': _public_job_title(row['job_title']),
             'date': row['published_jalali'],
             'source_site': row['source_site'],
             'source_url': _safe_source_url(row['source_url'])}
            for row in page_obj.object_list
        ]
        context.update({'experience_query': term, 'experience_page': page_obj,
                        'experience_cards': public_cards})

    context.update(dual_framework_context())
    # Product contract: one approved relevant experience may display a score,
    # but publication is separately feature-gated and OFF by default.
    from criteria_v2.sufficiency_v208 import publication_enabled, company_public_sufficiency
    if tab == 'ai' and publication_enabled():
        context['dual_sufficiency_public'] = True
        context['dual_sufficiency_data'] = company_public_sufficiency(c)
    return render(request, 'companies/detail.html', context)


@require_safe
def evaluation_guide(request):
    """Public, static explanation of the current 6+6 evidence and sufficiency rules."""
    from .sufficiency_ui_v244 import sufficiency_context
    return render(request, 'companies/evaluation_guide_v210.html', sufficiency_context())


@require_safe
def how_it_works(request):
    """Public, non-promotional explanation of the review and release workflow."""
    from .sufficiency_ui_v244 import sufficiency_context
    return render(request, 'companies/how_it_works_v210.html', sufficiency_context())


def company_map(request):
    """Prototype map; blank until independent editorial verification is complete."""
    return render(request, 'companies/map.html')


@require_safe
def approved_geojson(request):
    """Never publish unverified, stale or directly injected coordinates."""
    from .map_visibility_v232 import verified_company_locations
    rows = verified_company_locations()
    features = [
        {'type': 'Feature',
         'geometry': {'type': 'Point', 'coordinates': [float(row.longitude), float(row.latitude)]},
         'properties': {'company_id': row.company_id, 'name': row.company.display_name}}
        for row in rows
    ]
    response = JsonResponse({'type': 'FeatureCollection', 'features': features})
    response['Cache-Control'] = 'private, no-store, max-age=0'
    response['X-Robots-Tag'] = 'noindex, noarchive'
    return response
