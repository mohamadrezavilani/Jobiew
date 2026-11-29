"""OPTIONAL staff-only 6+6 indexed discovery with transactional revocation.

Unlike caching previous snapshots, a PostgreSQL statement-level trigger bumps
the database-wide generation on EVERY authoritative input-table mutation,
including raw SQL and bulk updates. This indexed path is used only if the
COMPLETE generation and the publication configuration still match. Otherwise
callers revert to the existing live-scanned, bounded safe path.

No public cutover, identity voting, private source texts or AI calls.
"""
import hashlib
import json
import os
from decimal import Decimal, ROUND_HALF_UP

from django.core.paginator import Paginator
from django.db import connection, transaction
from django.db.models import F

from criteria_v2.models import (
    CriteriaDiscoveryIndexRow, CriteriaDiscoveryIndexState,
    CriteriaCompanyReleaseEvent,
)
from criteria_v2.publication_state_v231 import release_flags_enabled
from criteria_v2.registry import axes_for
from experiences.job_families_v211 import FAMILY_KEYS
from .models import Company
from .public_scorecard_v210 import blank_source, public_scorecard


INDEX_VERSION = 'sixaxis_index_v229_1'
SCOPES = (('work', ''), *[('work', f) for f in sorted(FAMILY_KEYS)],
          ('interview', ''))
SCOPES_PER_COMPANY = len(SCOPES)
MAX_BUILD_BATCH = 5


class StaleDiscoveryIndex(ValueError):
    """The index cannot safely claim complete, current results."""


def index_config_digest():
    """All configuration that can change the meaning of released ratings."""
    options = {
        key: os.environ.get(key, default)
        for key, default in (
            ('JOBIEW_DUAL6_PUBLICATION_ENABLED', '0'),
            ('JOBIEW_GPT6_APPROVED_PUBLICATION_ENABLED', '0'),
            ('JOBIEW_COMPANY_RELEASE_ONLY_ENABLED', '0'),
            ('JOBIEW_MIN_SUFFICIENT_EXPERIENCES', '6'),
        )
    }
    options['schema'] = INDEX_VERSION
    return hashlib.sha256(json.dumps(options, sort_keys=True).encode('ascii')).hexdigest()


def _numeric(value):
    if value is None:
        return None
    if type(value) not in (int, float) or not 1 <= value <= 10:
        raise ValueError('INDEX_REQUIRES_RELEASABLE_NUMERIC_AXIS')
    return Decimal(str(value)).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)


def projection_values(source, kind):
    """Strictly whitelist six official numeric axes and sufficiency labels."""
    expected = axes_for(kind)
    if not isinstance(source, dict) or not isinstance(source.get('axes'), list):
        raise ValueError('INDEX_INVALID_SOURCE_SHAPE')
    if len(source['axes']) != 6:
        raise ValueError('INDEX_REQUIRES_SIX_AXES')
    clean_axes = []
    scores = []
    for official, supplied in zip(expected, source['axes']):
        if not isinstance(supplied, dict) or supplied.get('key') != official.key:
            raise ValueError('INDEX_WRONG_SOURCE_AXIS')
        count = supplied.get('count')
        score = _numeric(supplied.get('score'))
        if type(count) is not int or count < 0:
            raise ValueError('INDEX_INVALID_AXIS_COUNT')
        sufficiency = supplied.get('sufficiency')
        if sufficiency not in ('insufficient', 'partial', 'sufficient'):
            raise ValueError('INDEX_INVALID_SUFFICIENCY')
        if (score is None and (count != 0 or sufficiency != 'insufficient')
                or score is not None and (count == 0 or sufficiency == 'insufficient')):
            raise ValueError('INDEX_INCONSISTENT_NULL')
        scores.append(score)
        clean_axes.append({
            'key': official.key, 'label': official.label,
            'score': float(score) if score is not None else None,
            'count': count, 'sufficiency': sufficiency,
        })
    coverage = source.get('coverage_count')
    if type(coverage) is not int or coverage < 0:
        raise ValueError('INDEX_INVALID_COVERAGE')
    available = any(score is not None for score in scores)
    if (type(source.get('available')) is not bool
            or bool(source.get('available')) != available
            or (not available and coverage)
            or (available and coverage == 0)):
        raise ValueError('INDEX_AVAILABILITY_MISMATCH')
    full = all(score is not None for score in scores)
    sufficient = full and all(row['sufficiency'] == 'sufficient'
                              for row in clean_axes)
    if (type(source.get('full_coverage')) is not bool
            or type(source.get('all_sufficient')) is not bool
            or source['full_coverage'] != full
            or source['all_sufficient'] != sufficient):
        raise ValueError('INDEX_COVERAGE_MISMATCH')
    scored = [score for score in scores if score is not None]
    average = ((sum(scored) / len(scored)).quantize(
        Decimal('0.1'), rounding=ROUND_HALF_UP) if scored else None)
    clean_source = {
        'available': available,
        'coverage_count': coverage,
        'scored_axes': len(scored),
        'full_coverage': full,
        'all_sufficient': sufficient,
        'axes': clean_axes,
    }
    return {
        'source': clean_source, 'available': available,
        'coverage_count': coverage, 'average': average,
        'full_coverage': full, 'all_sufficient': sufficient,
        **{f'score_{n}': score for n, score in enumerate(scores, 1)},
    }


def build_index_batch(*, limit=1, apply=False):
    """Build at most 5 companies, 8 released numeric scopes each, per call.

    A global version-row lock serializes all stage writes and source mutation
    trigger commits. If anything changed since a previous batch, discard the
    incomplete index and start from the beginning; never silently mix epochs.
    """
    if type(limit) is not int or not 1 <= limit <= MAX_BUILD_BATCH:
        raise ValueError('Invalid bounded build size')
    if connection.vendor != 'postgresql':
        raise ValueError('Index requires PostgreSQL trigger invalidation')
    # During this pilot, never modify/read-index the real production DB,
    # even if an operator accidentally enables the builder switch there.
    database = str(connection.settings_dict.get('NAME') or '')
    expected_stage = os.environ.get('JOBIEW_STAGING_DB_NAME', '')
    if (database in ('', 'jobiew') or expected_stage in ('', 'jobiew')
            or database != expected_stage
            or os.environ.get('JOBIEW_STAGING_RELEASED_AI_PREVIEW_ENABLED') != '1'):
        raise ValueError('INDEX_BUILD_REQUIRES_ISOLATED_STAGING_DATABASE')
    if not release_flags_enabled():
        raise ValueError('Released AI gate is disabled')
    if apply and os.environ.get('JOBIEW_DISCOVERY_INDEX_BUILD_V229_ENABLED', '0') != '1':
        raise ValueError('Index rebuild write gate disabled')
    state = CriteriaDiscoveryIndexState.objects.get(singleton=1)
    signature = index_config_digest()
    if not apply:
        return {'mode':'DRY_RUN_READ_ONLY', 'version':INDEX_VERSION,
                'database_generation': state.generation,
                'ready':state.ready_generation == state.generation
                        and state.config_sha256 == signature,
                'batch_limit':limit, 'companies_processed':0,
                'source_text_in_output':False, 'writes':0}
    with transaction.atomic():
        state = CriteriaDiscoveryIndexState.objects.select_for_update().get(singleton=1)
        generation = state.generation
        if state.ready_generation == generation and state.config_sha256 == signature:
            return {'mode':'APPLY', 'version':INDEX_VERSION,
                    'ready':True, 'already_current':True,
                    'batch_limit':limit, 'companies_processed':0,
                    'source_text_in_output':False, 'writes':0}
        if (state.building_generation != generation
                or state.config_sha256 != signature):
            CriteriaDiscoveryIndexRow.objects.all().delete()
            state.build_cursor = ''
            state.ready_generation = None
            state.building_generation = generation
            state.config_sha256 = signature
        rows = list(Company.objects.filter(
            pk__gt=state.build_cursor).order_by('pk')[:limit + 1])
        candidates = rows[:limit]
        for company in candidates:
            release = (CriteriaCompanyReleaseEvent.objects.filter(
                company=company).order_by('-created_at', '-pk').first())
            release_id = (release.pk if release and release.decision == 'published'
                          else None)
            for kind, family in SCOPES:
                card = public_scorecard(company, kind, family=family or None)
                values = projection_values(card['sources']['ai'], kind)
                if values['available'] and release_id is None:
                    raise ValueError('INDEX_VISIBLE_SCORE_WITHOUT_PUBLISHED_RELEASE')
                CriteriaDiscoveryIndexRow.objects.update_or_create(
                    company=company, source_kind=kind, family=family,
                    defaults={**values, 'release_event_id':release_id,
                              'build_generation':generation})
        if candidates:
            state.build_cursor = candidates[-1].pk
        completed = len(rows) <= limit
        if completed:
            expected = Company.objects.count() * SCOPES_PER_COMPANY
            actual = CriteriaDiscoveryIndexRow.objects.filter(
                build_generation=generation).count()
            if actual != expected:
                raise ValueError('INCOMPLETE_DISCOVERY_PROJECTION')
            state.ready_generation = generation
            state.build_cursor = ''
            state.building_generation = None
        state.save(update_fields=[
            'build_cursor', 'ready_generation', 'building_generation', 'config_sha256'])
    return {
        'mode':'APPLY', 'version':INDEX_VERSION,
        'ready':completed, 'batch_limit':limit,
        'companies_processed':len(candidates),
        'more_batches':not completed,
        'source_text_in_output':False,
        'writes':len(candidates)*SCOPES_PER_COMPANY,
    }


def current_index_generation():
    """None until a fully built PostgreSQL-only index is genuinely current."""
    database = str(connection.settings_dict.get('NAME') or '')
    stage = os.environ.get('JOBIEW_STAGING_DB_NAME', '')
    if (os.environ.get('JOBIEW_DISCOVERY_INDEX_V229_ENABLED', '0') != '1'
            or connection.vendor != 'postgresql'
            or stage in ('', 'jobiew') or database != stage
            or os.environ.get('JOBIEW_STAGING_RELEASED_AI_PREVIEW_ENABLED') != '1'
            or not release_flags_enabled()):
        return None
    try:
        state = CriteriaDiscoveryIndexState.objects.get(singleton=1)
    except CriteriaDiscoveryIndexState.DoesNotExist:
        return None
    if (state.ready_generation is None
            or state.generation != state.ready_generation
            or state.config_sha256 != index_config_digest()):
        return None
    return state.ready_generation


def verify_index_generation(token):
    """Fail closed if source rights/release changed while preparing the page."""
    if token is None or current_index_generation() != token:
        raise StaleDiscoveryIndex('INDEX_STALE_OR_REVOKED')


def indexed_discovery_page(qs, request, *, kind, family, minimums,
                           coverage, sort):
    """Use SQL indexed numeric axes for the entire matching directory.

    None means index unavailable: caller must use *complete* bounded live
    scanning. Never use a partial/stale index or silently omit companies.
    """
    generation = current_index_generation()
    if generation is None:
        return None
    filters = {
        'discovery_index_rows__source_kind':kind,
        'discovery_index_rows__family':family or '',
        'discovery_index_rows__build_generation':generation,
    }
    if minimums and coverage == 'none':
        return Paginator(qs.none(), 24).get_page(1), {}, generation
    if coverage == 'none':
        filters['discovery_index_rows__available'] = False
    elif minimums or family or coverage in ('sufficient','partial'):
        filters['discovery_index_rows__available'] = True
    if coverage == 'sufficient':
        filters['discovery_index_rows__all_sufficient'] = True
    elif coverage == 'partial':
        filters['discovery_index_rows__all_sufficient'] = False
    official_keys = [axis.key for axis in axes_for(kind)]
    for key, minimum in minimums.items():
        filters[f'discovery_index_rows__score_{official_keys.index(key)+1}__gte'] = minimum
    matched = qs.filter(**filters)
    if sort == 'ai_score':
        matched = matched.order_by(
            '-discovery_index_rows__available',
            F('discovery_index_rows__average').desc(nulls_last=True),
            '-discovery_index_rows__coverage_count',
            'display_name', 'pk')
    elif sort == 'ai_count':
        matched = matched.order_by(
            '-discovery_index_rows__available',
            '-discovery_index_rows__coverage_count',
            F('discovery_index_rows__average').desc(nulls_last=True),
            'display_name', 'pk')
    page = Paginator(matched, 24).get_page(request.GET.get('page'))
    companies = list(page.object_list)
    page.object_list = companies
    stored = list(CriteriaDiscoveryIndexRow.objects.filter(
        company_id__in=[c.pk for c in companies],
        source_kind=kind, family=family or '',
        build_generation=generation))
    if len(stored) != len(companies):
        raise StaleDiscoveryIndex('INDEX_ROWS_INCOMPLETE')
    cards = {}
    for row in stored:
        try:
            checked = projection_values(row.source, kind)
        except ValueError as error:
            raise StaleDiscoveryIndex('INDEX_INVALID_NUMERIC_SOURCE') from error
        if (row.available != checked['available']
                or row.coverage_count != checked['coverage_count']
                or row.average != checked['average']
                or row.full_coverage != checked['full_coverage']
                or row.all_sufficient != checked['all_sufficient']
                or any(getattr(row, f'score_{i}') != checked[f'score_{i}']
                       for i in range(1, 7))
                or (row.available and row.release_event_id is None)):
            raise StaleDiscoveryIndex('INDEX_COLUMN_MISMATCH_OR_MISSING_RELEASE')
        if row.available:
            cards[row.company_id] = {
                'company_id':row.company_id, 'kind':kind,
                'job_family':family, 'sources':{
                    'ai':checked['source'], 'users':blank_source(kind)},
                'user_voting_available':False,
            }
    verify_index_generation(generation)
    return page, cards, generation
