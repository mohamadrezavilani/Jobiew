"""Global six-axis discovery filters with released-source coherence and pre-pagination.

The expensive scoring path scans only the latest *published* companies, then
rechecks every public score live. Never evaluate private checkpoint proposals
as a shortcut. No user-vote scores exist yet; never simulate them.
"""
import os
from decimal import Decimal, ROUND_HALF_UP

from django.core.paginator import Paginator
from django.db.models import OuterRef, Subquery

from criteria_v2.models import CriteriaCompanyReleaseEvent
from criteria_v2.publication_state_v231 import release_flags_enabled
from criteria_v2.registry import axes_for
from experiences.job_families_v211 import JOB_FAMILIES, FAMILY_KEYS
from .homepage_preview_v219 import directory_queryset, homepage_context
from .public_scorecard_v210 import company_matches, public_scorecard


class InvalidDiscoveryFilter(ValueError):
    pass


SORTS = frozenset(('most', 'name', 'ai_score', 'ai_count'))
COVERAGE = frozenset(('all', 'sufficient', 'partial', 'none'))
MAX_LIVE_RELEASE_SCAN = 2500  # hard upper bound even with an env override
DEFAULT_LIVE_RELEASE_SCAN = 120  # conservative for 1 vCPU / 1 GB staging
MAX_FULL_AI_SORT = 10000


def _single(query, key, default=''):
    values = query.getlist(key)
    if len(values) > 1:
        raise InvalidDiscoveryFilter('Repeated filter parameter')
    return values[0] if values else default


def parse_discovery_filters(query, kind):
    """Untrusted query parser; only keys matching the selected 6-axis registry."""
    if kind not in ('work', 'interview'):
        raise InvalidDiscoveryFilter('Unknown experience kind')
    registry = axes_for(kind)
    allowed = {axis.key for axis in registry}
    minimums = {}
    for key in query:
        if not key.startswith('min_'):
            continue
        axis = key[4:]
        if axis not in allowed:
            raise InvalidDiscoveryFilter('Wrong criterion for selected experience kind')
        raw = _single(query, key)
        if not raw:
            continue
        if raw not in {str(i) for i in range(1, 11)}:
            raise InvalidDiscoveryFilter('Each minimum must be an integer from 1 to 10')
        minimums[axis] = int(raw)
    coverage = _single(query, 'coverage', 'all')
    coverage = {'enough': 'sufficient', 'low': 'none'}.get(coverage, coverage)
    if coverage not in COVERAGE:
        raise InvalidDiscoveryFilter('Unknown coverage option')
    sort = _single(query, 'sort', 'most')
    if sort not in SORTS:
        raise InvalidDiscoveryFilter('Unknown sort option')
    family = _single(query, 'family') or None
    if family is not None and (kind != 'work' or family not in FAMILY_KEYS):
        raise InvalidDiscoveryFilter('Job family is available only for work')
    return {'minimums': minimums, 'coverage': coverage,
            'sort': sort, 'family': family}


def _published_candidates(queryset):
    if not release_flags_enabled():
        return queryset.none()
    latest = (CriteriaCompanyReleaseEvent.objects
              .filter(company_id=OuterRef('pk'))
              .order_by('-created_at', '-pk')
              .values('decision')[:1])
    return queryset.annotate(
        _v211_release_decision=Subquery(latest)
    ).filter(_v211_release_decision='published')


def configured_live_release_scan_cap():
    """Bound expensive live rechecks without silently dropping any company.

    A staging operator may tune the cap after measuring real query time and
    memory. Invalid settings fail closed rather than accidentally removing a cap.
    """
    raw = os.environ.get('JOBIEW_DISCOVERY_MAX_LIVE_RELEASE_SCAN',
                         str(DEFAULT_LIVE_RELEASE_SCAN))
    if not raw.isdecimal():
        raise InvalidDiscoveryFilter('Invalid live discovery scan limit')
    value = int(raw)
    if not 1 <= value <= MAX_LIVE_RELEASE_SCAN:
        raise InvalidDiscoveryFilter('Discovery scan limit outside supported range')
    return value


def _public_ai_scores(queryset, kind, family):
    """Preflight release count *before* any expensive per-company score recheck."""
    released = _published_candidates(queryset)
    cap = configured_live_release_scan_cap()
    # A single bounded DB probe is much cheaper than discovering the 121st
    # released company after already recomputing 120 evidence-heavy scorecards.
    # Re-sort by PK for the probe; do not modify actual discovery ordering.
    if released.order_by('pk').values_list('pk', flat=True)[cap:cap + 1].exists():
        raise InvalidDiscoveryFilter('Too many released companies; narrow the query')
    approved = {}
    for company in released.iterator(chunk_size=50):
        result = public_scorecard(company, kind, family=family)
        if result['sources']['ai']['available']:
            approved[company.pk] = result
    return approved


def _mean(source):
    scored = [Decimal(str(axis['score']))
              for axis in source['axes'] if axis['score'] is not None]
    if not scored:
        return None
    return (sum(scored) / len(scored)).quantize(
        Decimal('0.1'), rounding=ROUND_HALF_UP)


def _score_sort(company, scores, sort):
    ai = scores.get(company.pk, {}).get('sources', {}).get('ai')
    if not ai:
        return (1, 0, 0, company.display_name, company.pk)
    average = _mean(ai)
    coverage = ai['coverage_count']
    if sort == 'ai_count':
        return (0, -coverage, -float(average or 0), company.display_name, company.pk)
    return (0, -float(average or 0), -coverage, company.display_name, company.pk)


def discovery_context(request, *, map_only=False):
    """Never filter only the first 24 cards: compute matches before pagination."""
    requested_kind = request.GET.get('mode', 'work')
    kind = requested_kind if requested_kind in ('work', 'interview') else 'work'
    criteria = parse_discovery_filters(request.GET, kind)
    sort, coverage = criteria['sort'], criteria['coverage']
    if map_only and sort in ('most', 'name'):
        sort = 'ai_count'  # reference default while direct user voting is disabled
    family, minimums = criteria['family'], criteria['minimums']
    advanced = bool(minimums or family or coverage != 'all' or sort in ('ai_score', 'ai_count'))
    # Ordinary browsing gets a page. Advanced filters must instead compute a
    # full, released, rights-checked result BEFORE pagination; skip the base
    # directory COUNT and page read that would be thrown away.
    context = homepage_context(request, paginate=not advanced, map_only=map_only)
    scorecards = {}
    if advanced:
        qs = directory_queryset(q=context['q'], mode=kind,
                                verified=context['verified'],
                                has_records=context['has_records'], map_only=map_only)
        order = ('display_name', 'pk') if sort == 'name' else (
            '-experience_count', 'display_name', 'pk')
        qs = qs.order_by(*order)
        # Optional read-index is a COMPLETE generation across ALL companies,
        # with PostgreSQL statement triggers invalidating it on every upstream
        # rights, review, score, company or publication mutation. Never trust a
        # partial build or widen visibility when the index is unavailable.
        from .discovery_index_v229 import (
            StaleDiscoveryIndex, indexed_discovery_page,
        )
        try:
            indexed = indexed_discovery_page(
                qs, request, kind=kind, family=family,
                minimums=minimums, coverage=coverage, sort=sort)
        except StaleDiscoveryIndex as error:
            raise InvalidDiscoveryFilter(
                'Discovery index changed; retry after review') from error
        if indexed is not None:
            page, scorecards, generation = indexed
            context['projection_generation'] = generation
        else:
            # Existing complete bounded live fallback. Do not return a subset
            # and call it a full sorted/filtered directory.
            if (sort in ('ai_score', 'ai_count') and not minimums
                    and not family and coverage == 'all'
                    and qs.order_by().values_list(
                        'pk', flat=True)[:MAX_FULL_AI_SORT + 1].count()
                    > MAX_FULL_AI_SORT):
                raise InvalidDiscoveryFilter('Too many companies to sort by scores')
            if coverage == 'none' and not minimums:
                approved = _public_ai_scores(qs, kind, family)
                page = Paginator(
                    qs.exclude(pk__in=approved), 24).get_page(request.GET.get('page'))
                scorecards = {}
            else:
                if coverage == 'none' and minimums:
                    accepted = []
                else:
                    approved = _public_ai_scores(qs, kind, family)
                    if family or minimums or coverage != 'all':
                        accepted = [
                            company for company in qs.filter(pk__in=approved)
                            if company_matches(
                                approved[company.pk], minimums, coverage=coverage)
                        ]
                    else:
                        accepted = list(qs)
                    if sort in ('ai_score', 'ai_count'):
                        if map_only and sort == 'ai_count':
                            # Reference sorts by source count, without an extra
                            # score ranking when counts tie.
                            accepted.sort(key=lambda company: (
                                -approved.get(company.pk, {}).get('sources', {}).get(
                                    'ai', {}).get('coverage_count', 0),
                                company.display_name, company.pk))
                        else:
                            accepted.sort(key=lambda company: _score_sort(company, approved, sort))
                    scorecards = {
                        company.pk: approved[company.pk] for company in accepted
                        if company.pk in approved
                    }
                page = Paginator(accepted, 24).get_page(request.GET.get('page'))
        context['page'] = page
    else:
        # Ordinary browsing needs a scorecard for only the *visible page*.
        # Do not perform 24 expensive rights/axis rescans for companies
        # without a current published release. A held/newly unapproved
        # release fails closed; the scorecard still rechecks live rights.
        page_companies = list(context['page'].object_list)
        context['page'].object_list = page_companies
        if page_companies:
            from .models import Company
            scorecards = _public_ai_scores(
                Company.objects.filter(pk__in=[company.pk for company in page_companies]),
                kind, None)
    # Keep URL state without exposing arbitrary query keys or duplicate controls.
    raw = request.GET.copy()
    raw.pop('page', None)
    valid = {'q', 'mode', 'sort', 'verified', 'has_records', 'family',
             'coverage', *('min_'+axis.key for axis in axes_for(kind))}
    kept = [(key, raw.get(key)) for key in valid
            if key in raw and key != 'page']
    # Stable ordering makes shareable URLs deterministic.
    if map_only:
        kept = [(key, value) for key, value in kept if key != 'sort']
        kept.append(('sort', sort))
    kept.sort(key=lambda pair: pair[0])
    from urllib.parse import urlencode
    preserved = urlencode(kept)
    # Remove one active condition without losing search, mode or other filters.
    # Build from normalized values; never copy arbitrary query keys into links.
    params = {'mode': kind, 'sort': sort}
    if context['q']:
        params['q'] = context['q']
    labels = {}
    if context['verified']:
        params['verified'] = '1'
        labels['verified'] = 'هویت و زمینهٔ فعالیت تأییدشده'
    if context['has_records']:
        params['has_records'] = '1'
        labels['has_records'] = 'دارای تجربهٔ قابل فهرست'
    if family:
        params['family'] = family
        labels['family'] = 'حوزهٔ شغلی: ' + dict(JOB_FAMILIES)[family]
    if coverage != 'all':
        params['coverage'] = coverage
        labels['coverage'] = {
            'sufficient': 'پوشش: تمام شش بُعد کافی',
            'partial': 'پوشش: محدود',
            'none': 'پوشش: بدون امتیاز منتشرشده',
        }[coverage]
    for axis in axes_for(kind):
        if axis.key in minimums:
            key = 'min_' + axis.key
            params[key] = minimums[axis.key]
            labels[key] = f'{axis.label}: حداقل {minimums[axis.key]}'
    active_filters = [
        {'label': label, 'query': urlencode(
            [(key, value) for key, value in params.items() if key != removed])}
        for removed, label in labels.items()
    ]
    clear_filters_query = urlencode({
        key: value for key, value in params.items() if key in ('mode', 'sort', 'q')
    })
    context.update({
        'sort': sort, 'coverage': coverage, 'job_family': family,
        'families': JOB_FAMILIES if kind == 'work' else (),
        'filter_axes': [
            {'key': axis.key, 'label': axis.label,
             'name': 'min_' + axis.key, 'minimum': minimums.get(axis.key)}
            for axis in axes_for(kind)
        ],
        'filter_scores': range(1, 11),
        'filter_minimums': minimums,
        'filter_active_count': len(active_filters),
        'active_filters': active_filters,
        'clear_filters_query': clear_filters_query,
        'scorecards': scorecards,
        'company_count': context['page'].paginator.count,
        'preserved_query': preserved,
    })
    return context
