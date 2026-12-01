"""Private v2.0.19 integration of the supplied homepage, without mock rankings.

The preview reads only public company metadata. It deliberately does not access
CriteriaAnalysis, CriteriaAxisScore or unpublished rollups. Never replaces /.
"""
import os
from django.conf import settings
from django.db import connection
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404
from django.http.request import validate_host
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from .models import Company
from .search_v210 import search_companies
from criteria_v2.registry import axes_for


def isolated_staging_ai_preview_allowed():
    """Only a separate staging database may exercise released 6+6 preview.

    Publication flags are never sufficient by themselves. The regular public
    homepage and direct-vote endpoints remain separately gated. This function
    NEVER overrides source rights or scores and cannot enable previews on the
    production database named jobiew.
    """
    database_name = str(connection.settings_dict.get('NAME') or '')
    expected_staging_db = os.environ.get('JOBIEW_STAGING_DB_NAME', '')
    return (
        connection.vendor == 'postgresql'
        and expected_staging_db not in ('', 'jobiew')
        and database_name == expected_staging_db
        and os.environ.get('JOBIEW_STAGING_RELEASED_AI_PREVIEW_ENABLED', '0') == '1'
        and os.environ.get('JOBIEW_HOMEPAGE_STAGING_ENABLED', '0') == '1'
        and os.environ.get('JOBIEW_HOMEPAGE_PREVIEW_ENABLED', '0') == '1'
        and os.environ.get('JOBIEW_DUAL6_PUBLICATION_ENABLED', '0') == '1'
        and os.environ.get('JOBIEW_GPT6_APPROVED_PUBLICATION_ENABLED', '0') == '1'
        and os.environ.get('JOBIEW_COMPANY_RELEASE_ONLY_ENABLED', '0') == '1'
        and os.environ.get('JOBIEW_HOMEPAGE_PUBLIC_ENABLED', '0') == '0'
        and os.environ.get('JOBIEW_SIX_VOTING_WRITE_ENABLED', '0') == '0'
        and os.environ.get('JOBIEW_IDENTITY_VOTE_PROVIDER_ENABLED', '0') == '0'
        and database_name not in ('', 'jobiew')
    )


def authorize_home_preview(request):
    if os.environ.get('JOBIEW_HOMEPAGE_PREVIEW_ENABLED', '0') != '1':
        raise Http404('Homepage preview disabled')
    if not settings.DEBUG:
        if os.environ.get('JOBIEW_HOMEPAGE_STAGING_ENABLED', '0') != '1':
            raise Http404('Homepage staging disabled')
        # Traditionally staging required publication=0, so it could never
        # preview *actual released scores*. Permit a narrowly opted-in,
        # separate-database staff preview while retaining all per-source
        # rights/approval checks. Never allow this on the production DB.
        if (os.environ.get('JOBIEW_DUAL6_PUBLICATION_ENABLED', '0') != '0'
                and not isolated_staging_ai_preview_allowed()):
            raise Http404('Released AI staging preview requires isolated database')
        expected = os.environ.get('JOBIEW_HOMEPAGE_STAGING_HOST', '').lower().strip()
        public = os.environ.get('JOBIEW_HOMEPAGE_PUBLIC_HOST', '').lower().strip()
        # An explicitly named, different public hostname is required: a typo
        # in a staging env must never unlock this private view on production.
        if (not expected or not public or expected == public or
                validate_host(public, settings.ALLOWED_HOSTS) or
                '/' in expected or ':' in expected or '/' in public or ':' in public or
                request.get_host().split(':', 1)[0].lower() != expected or
                not request.is_secure()):
            raise Http404('Homepage staging requires a separate HTTPS host')
    user = request.user
    if not (user.is_authenticated and user.is_active and user.is_staff and
            user.has_perm('companies.view_company')):
        raise PermissionDenied('Staff company-view permission required')




def directory_queryset(*, q='', mode='work', verified=False, has_records=False, map_only=False):
    """Canonical source-safe company queryset for legacy home and v2.1 filters.

    Source counters are never trusted; all archive counts are computed from
    currently public-listable metadata with one distinct experience per row.
    """
    # Match the existing public company-detail archive visibility policy.
    # The imported `source_*_count` is not authoritative: it can include
    # duplicate, blocked or rejected items that must not be counted here.
    public_rows = (
        Q(experiences__source_kind=mode)
        & (Q(experiences__source_url__startswith='https://') |
           Q(experiences__source_url__startswith='http://'))
        & ~Q(experiences__copyright_review='blocked')
        & ~Q(experiences__company_attribution_status='rejected')
        & ~Q(experiences__independence_status='duplicate')
    )
    queryset = Company.objects.all()
    if map_only:
        # Same exact source-backed eligibility as the public pin endpoint,
        # before scoring, filtering, counting, sorting and pagination.
        from .map_visibility_v232 import verified_company_locations
        queryset = queryset.filter(pk__in=verified_company_locations().order_by().values('company_id'))
    if q:
        queryset = search_companies(queryset, q)
    if verified:
        queryset = queryset.filter(identity_status='verified', tech_status='verified', tehran_status='verified')
    queryset = queryset.annotate(experience_count=Count('experiences', filter=public_rows, distinct=True))
    if has_records:
        queryset = queryset.filter(experience_count__gt=0)
    return queryset


def homepage_context(request, *, paginate=True, map_only=False):
    """Public-listable metadata only; optionally defer the initial page query.

    Advanced filters compute a separate, full-result page after checking
    released scores. Counting the base directory first adds an unnecessary
    expensive DISTINCT/COUNT for every such request.
    """
    q = (request.GET.get('q') or '').strip()[:100]
    mode = request.GET.get('mode', 'work')
    mode = mode if mode in ('work', 'interview') else 'work'
    sort = request.GET.get('sort', 'most')
    sort = sort if sort in ('most', 'name') else 'most'
    verified = request.GET.get('verified') == '1'
    has_records = request.GET.get('has_records') == '1'
    queryset = directory_queryset(q=q, mode=mode, verified=verified, has_records=has_records, map_only=map_only)
    if sort == 'most':
        queryset = queryset.order_by('-experience_count', 'display_name', 'pk')
    else:
        queryset = queryset.order_by('display_name', 'pk')
    page = (Paginator(queryset, 24).get_page(request.GET.get('page'))
            if paginate else None)
    return {
        'page': page, 'q': q, 'mode': mode, 'sort': sort,
        'verified': verified, 'has_records': has_records,
        'criteria_axes': axes_for(mode),
    }

HOME_CSP = (
        "default-src 'self'; img-src 'self' data: blob:; "
        "script-src 'self' https://unpkg.com; "
        "style-src 'self' 'unsafe-inline' https://unpkg.com; "
        "font-src 'self' https://cdnjs.cloudflare.com data:; "
        "connect-src 'self' https://tiles.openfreemap.org https://unpkg.com; "
        "worker-src 'self' blob:; base-uri 'none'; frame-ancestors 'none'; "
        "form-action 'self'; object-src 'none'"
    )


def apply_homepage_headers(response, *, private):
    """Avoid caching or indexing unreviewed company profiles during rollout."""
    response['Cache-Control'] = 'private, no-store, no-cache, must-revalidate' if private else 'no-store, max-age=0'
    response['Pragma'] = 'no-cache'
    response['X-Robots-Tag'] = 'noindex, nofollow, noarchive' if private else 'noindex, noarchive'
    response['Referrer-Policy'] = 'no-referrer'
    response['Content-Security-Policy'] = HOME_CSP
    return response


@never_cache
@require_GET
def preview(request):
    authorize_home_preview(request)
    context = homepage_context(request)
    context.update({
        'is_public_home': False,
        'homepage_action_url': reverse('homepage-preview-v219'),
        'company_directory_url': reverse('company-index'),
    })
    return apply_homepage_headers(
        render(request, 'companies/homepage_preview_v219.html', context), private=True
    )
