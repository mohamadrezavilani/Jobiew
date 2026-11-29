"""Releasable numeric-only projection, PostgreSQL raw-write invalidation, strict off defaults."""
import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase, SimpleTestCase, override_settings
from django.test.client import RequestFactory
from django.urls import reverse

from companies.discovery_index_v229 import (
    SCOPES_PER_COMPANY, StaleDiscoveryIndex, build_index_batch,
    current_index_generation, indexed_discovery_page, projection_values,
)
from companies.homepage_preview_v219 import directory_queryset
from companies.models import Company
from companies.public_scorecard_v210 import blank_source
from experiences.models import PublicExperience, ExperienceReviewEvent
from criteria_v2.models import (
    CriteriaCompanyReleaseEvent, CriteriaDiscoveryIndexRow,
    CriteriaDiscoveryIndexState,
)
from criteria_v2.registry import axes_for


def synthetic_released_axis(kind, score):
    """CI synthetic ONLY; must never substitute for independent source rights."""
    result = blank_source(kind)
    result['available'] = True
    result['coverage_count'] = 1
    result['scored_axes'] = 1
    result['axes'][0] = {
        **result['axes'][0],
        'score': score, 'count': 1, 'sufficiency': 'partial',
    }
    return result


class IndexedSourceContractV229Tests(SimpleTestCase):
    def test_migration_never_installs_global_trigger_on_production_jobiew(self):
        from importlib import import_module
        from types import SimpleNamespace
        from unittest.mock import Mock
        migration = import_module(
            'criteria_v2.migrations.0009_discovery_index_epoch_v229')
        editor = SimpleNamespace(
            connection=SimpleNamespace(
                vendor='postgresql', settings_dict={'NAME': 'jobiew'}),
            execute=Mock())
        migration.install_triggers(None, editor)
        migration.remove_triggers(None, editor)
        editor.execute.assert_not_called()
        editor.connection.settings_dict['NAME'] = 'jobiew_stage'
        migration.install_triggers(None, editor)
        self.assertEqual(editor.execute.call_count,
                         len(migration.DIRTY_TABLES) + 1)

    def test_eight_scope_contract_and_strict_null_dimensions(self):
        self.assertEqual(SCOPES_PER_COMPANY, 8)
        for kind in ('work', 'interview'):
            clean = projection_values(blank_source(kind), kind)
            self.assertFalse(clean['available'])
            self.assertIsNone(clean['score_1'])
            self.assertEqual(clean['coverage_count'], 0)
            self.assertIsNone(clean['average'])
            self.assertEqual(len(clean['source']['axes']), 6)
            scored = projection_values(synthetic_released_axis(kind, 8), kind)
            self.assertEqual(scored['score_1'], 8)
            self.assertIsNone(scored['score_2'])
            self.assertEqual(scored['average'], 8)
            self.assertEqual(scored['source']['axes'][0]['key'],
                             axes_for(kind)[0].key)
            self.assertNotIn('evidence', str(scored))
            self.assertNotIn('explanation', str(scored))

    def test_reject_zero_invalid_count_unknown_axis_and_faked_availability(self):
        cases = []
        source = synthetic_released_axis('work', 8)
        source['axes'][0]['score'] = 0
        cases.append(source)
        source = synthetic_released_axis('work', 8)
        source['axes'][0]['key'] = 'private_or_wrong_axis'
        cases.append(source)
        source = synthetic_released_axis('work', 8)
        source['axes'][0]['count'] = 0
        cases.append(source)
        source = synthetic_released_axis('work', 8)
        source['available'] = 'true'
        cases.append(source)
        source = synthetic_released_axis('work', 8)
        source['coverage_count'] = 0
        cases.append(source)
        source = synthetic_released_axis('work', 8)
        source['full_coverage'] = 'no'
        cases.append(source)
        for index, source in enumerate(cases):
            with self.subTest(case=index), self.assertRaises(ValueError):
                projection_values(source, 'work')


@override_settings(DEBUG=True)
class DiscoveryEpochPostgresV229Tests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.staff = get_user_model().objects.create_superuser(
            username='v229-index-reviewer', email='v229@example.test',
            password='synthetic-only',
        )
        cls.company1 = Company.objects.create(
            id='v229-index-a', display_name='شرکت اول تست ایندکس',
            source_name='test', source_url='https://example.test/v229-a')
        cls.company2 = Company.objects.create(
            id='v229-index-b', display_name='شرکت دوم تست ایندکس',
            source_name='test', source_url='https://example.test/v229-b')

    def setUp(self):
        if connection.vendor != 'postgresql':
            self.skipTest('Statement trigger contract requires PostgreSQL')

    def flags(self):
        return {
            'JOBIEW_STAGING_DB_NAME':str(connection.settings_dict['NAME']),
            'JOBIEW_STAGING_RELEASED_AI_PREVIEW_ENABLED':'1',
            'JOBIEW_DUAL6_PUBLICATION_ENABLED':'1',
            'JOBIEW_GPT6_APPROVED_PUBLICATION_ENABLED':'1',
            'JOBIEW_COMPANY_RELEASE_ONLY_ENABLED':'1',
            'JOBIEW_DISCOVERY_INDEX_BUILD_V229_ENABLED':'1',
            'JOBIEW_DISCOVERY_INDEX_V229_ENABLED':'1',
        }

    def test_global_trigger_tracks_mutations_even_before_first_build(self):
        """A source write racing a freshly started build must not be missed."""
        state = CriteriaDiscoveryIndexState.objects.get(singleton=1)
        CriteriaDiscoveryIndexState.objects.filter(singleton=1).update(
            building_generation=None, ready_generation=None)
        previous = CriteriaDiscoveryIndexState.objects.get(singleton=1)
        Company.objects.filter(pk=self.company1.pk).update(
            display_name='تغییر آزمایشی پیش از شروع ساخت')
        afterwards = CriteriaDiscoveryIndexState.objects.get(singleton=1)
        self.assertGreater(afterwards.generation, previous.generation)
        self.assertIsNone(afterwards.ready_generation)

    def test_company_and_rights_inputs_revokes_ready_on_raw_orm_update(self):
        state = CriteriaDiscoveryIndexState.objects.get(singleton=1)
        baseline = state.generation
        CriteriaDiscoveryIndexState.objects.filter(singleton=1).update(
            ready_generation=baseline)
        Company.objects.filter(pk=self.company1.pk).update(identity_status='verified')
        updated = CriteriaDiscoveryIndexState.objects.get(singleton=1)
        self.assertGreater(updated.generation, baseline)
        self.assertIsNone(updated.ready_generation)

    def test_source_rights_change_invalidates_even_if_only_review_log_changes(self):
        exp = PublicExperience.objects.create(
            company=self.company1, source_kind='work',
            title='PRIVATE_TEST_SOURCE_NOT_FOR_OUTPUT',
            body='PRIVATE_TEST_BODY_NOT_FOR_OUTPUT',
            source_url='https://example.test/v229/right-review',
            content_sha256='d'*64)
        state = CriteriaDiscoveryIndexState.objects.get(singleton=1)
        CriteriaDiscoveryIndexState.objects.filter(singleton=1).update(
            ready_generation=state.generation)
        event = ExperienceReviewEvent.objects.create(
            experience=exp, reviewer=self.staff, review_field='copyright',
            decision='blocked',
            rationale='تست محدود کردن مجوز متن و باطل‌شدن ایندکس.',
        )
        revoked = CriteriaDiscoveryIndexState.objects.get(singleton=1)
        self.assertGreater(revoked.generation, state.generation)
        self.assertIsNone(revoked.ready_generation)
        CriteriaDiscoveryIndexState.objects.filter(singleton=1).update(
            ready_generation=revoked.generation)
        ExperienceReviewEvent.objects.filter(pk=event.pk).update(
            decision='pending')
        raw_changed = CriteriaDiscoveryIndexState.objects.get(singleton=1)
        self.assertGreater(raw_changed.generation, revoked.generation)
        self.assertIsNone(raw_changed.ready_generation)

    def test_releases_and_holds_invalidate_even_without_model_save(self):
        release = CriteriaCompanyReleaseEvent.objects.create(
            company=self.company1, reviewer=self.staff,
            decision='published', approved_runs={'1': 'a'*64},
            note='انتشار فقط برای تست ایندکس و اعتبار تصمیم‌های جدید.',
        )
        state = CriteriaDiscoveryIndexState.objects.get(singleton=1)
        CriteriaDiscoveryIndexState.objects.filter(singleton=1).update(
            ready_generation=state.generation)
        # raw queryset UPDATE bypasses append-only model save deliberately:
        # the *global trigger*, not model save, is the revocation guarantee.
        CriteriaCompanyReleaseEvent.objects.filter(pk=release.pk).update(
            decision='held', approved_runs={})
        new = CriteriaDiscoveryIndexState.objects.get(singleton=1)
        self.assertGreater(new.generation, state.generation)
        self.assertIsNone(new.ready_generation)

    def test_full_eight_scope_index_build_and_mutation_fallback(self):
        with patch.dict('os.environ', self.flags()):
            before = CriteriaDiscoveryIndexRow.objects.count()
            dry = build_index_batch(limit=1)
            self.assertEqual(dry['mode'], 'DRY_RUN_READ_ONLY')
            self.assertEqual(CriteriaDiscoveryIndexRow.objects.count(), before)
            first = build_index_batch(limit=1, apply=True)
            self.assertFalse(first['ready'])
            self.assertIsNone(current_index_generation())
            second = build_index_batch(limit=1, apply=True)
            self.assertTrue(second['ready'])
            epoch = current_index_generation()
            self.assertIsNotNone(epoch)
            self.assertEqual(CriteriaDiscoveryIndexRow.objects.count(),
                             2 * SCOPES_PER_COMPANY)
            qs = directory_queryset().order_by('display_name', 'pk')
            request = RequestFactory().get('/internal/home-v210-preview/',
                                           {'coverage':'none'})
            page, cards, observed_generation = indexed_discovery_page(
                qs, request, kind='work', family=None, minimums={},
                coverage='none', sort='name')
            self.assertEqual(page.paginator.count, 2)
            self.assertEqual(cards, {})
            self.assertEqual(observed_generation, epoch)
            # Source/company mutation invalidates all precomputed projections,
            # even when performed via QuerySet.update without model hooks.
            Company.objects.filter(pk=self.company2.pk).update(
                display_name='شرکت تغییرکرده در تست ایندکس')
            self.assertIsNone(current_index_generation())
            self.assertIsNone(indexed_discovery_page(
                qs, request, kind='work', family=None, minimums={},
                coverage='none', sort='name'))

    def test_indexed_global_minimums_family_and_tamper_rejection(self):
        # A synthetic published release is used ONLY in CI. The live producer
        # is never mocked in staging/prod; permissions are fully revalidated.
        CriteriaCompanyReleaseEvent.objects.create(
            company=self.company1, reviewer=self.staff,
            decision='published', approved_runs={'1': 'a'*64},
            note='تأیید مصنوعیِ صرفاً آزمایشی برای آزمون محور جست‌وجو.',
        )
        def fake_scorecard(company, kind, *, family=None):
            scored = (company.pk == self.company1.pk and kind == 'work'
                      and family in (None, 'tech_product_data'))
            return {'sources': {'ai': (
                synthetic_released_axis(kind, 8) if scored
                else blank_source(kind))}}
        with patch.dict('os.environ', self.flags()), patch(
            'companies.discovery_index_v229.public_scorecard',
            side_effect=fake_scorecard,
        ):
            done = build_index_batch(limit=5, apply=True)
            self.assertTrue(done['ready'])
            qs = directory_queryset().order_by('display_name', 'pk')
            request = RequestFactory().get('/internal/home-v210-preview/',
                                           {'min_' + axes_for('work')[0].key:'8'})
            response = indexed_discovery_page(
                qs, request, kind='work', family=None,
                minimums={axes_for('work')[0].key:8},
                coverage='all', sort='ai_score')
            page, cards, _ = response
            self.assertEqual(page.paginator.count, 1)
            self.assertEqual(list(cards), [self.company1.pk])
            self.assertEqual(cards[self.company1.pk]['sources']['ai']['axes'][0]['score'], 8)
            self.assertFalse(cards[self.company1.pk]['sources']['users']['available'])
            family = indexed_discovery_page(
                qs, request, kind='work', family='tech_product_data',
                minimums={axes_for('work')[0].key:8},
                coverage='all', sort='ai_count')
            self.assertEqual(family[0].paginator.count, 1)
            interview = indexed_discovery_page(
                qs, request, kind='interview', family=None,
                minimums={}, coverage='none', sort='name')
            self.assertEqual(interview[0].paginator.count, 2)
            # Tampering with numeric payload may not make private text public:
            # it is rejected if it no longer matches six official columns.
            CriteriaDiscoveryIndexRow.objects.filter(
                company=self.company1, source_kind='work', family='').update(
                    source={'secret':'PRIVATE_TEXT_MUST_NOT_LEAK'})
            with self.assertRaises(StaleDiscoveryIndex):
                indexed_discovery_page(
                    qs, request, kind='work', family=None,
                    minimums={}, coverage='all', sort='ai_score')

    def test_staff_preview_uses_sql_index_before_unfiltered_score_sort_cap(self):
        """Integration: rendered page must not secretly rescan all rights."""
        with patch.dict('os.environ', {
            **self.flags(),
            'JOBIEW_HOME_V210_PREVIEW_ENABLED':'1',
            'JOBIEW_HOMEPAGE_PREVIEW_ENABLED':'1',
        }):
            build = build_index_batch(limit=5, apply=True)
            self.assertTrue(build['ready'])
            self.client.force_login(self.staff)
            with (patch('companies.discovery_v211.MAX_FULL_AI_SORT', 1),
                  patch('companies.discovery_v211._public_ai_scores',
                        side_effect=AssertionError('Live full scan must be bypassed'))):
                response = self.client.get(reverse('home-v210-preview'), {
                    'sort':'ai_score',
                })
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.context['page'].paginator.count, 2)
            self.assertIn('projection_generation', response.context)
            self.assertEqual(len(response.context['cards']), 2)
            self.assertTrue(all(not card['ai']['available']
                                for card in response.context['cards']))
            self.assertIn('no-store', response['Cache-Control'])

    def test_no_live_index_on_production_name_or_missing_read_switch(self):
        with patch.dict('os.environ', self.flags()):
            state = CriteriaDiscoveryIndexState.objects.get(singleton=1)
            CriteriaDiscoveryIndexState.objects.filter(singleton=1).update(
                ready_generation=state.generation)
            with patch.dict('os.environ', {
                'JOBIEW_DISCOVERY_INDEX_V229_ENABLED':'0'}):
                self.assertIsNone(current_index_generation())
            with patch.dict('os.environ', {
                'JOBIEW_STAGING_DB_NAME':'jobiew'}):
                self.assertIsNone(current_index_generation())
        self.assertFalse(CriteriaDiscoveryIndexRow.objects.filter(
            source__has_key='secret').exists())


    def test_staging_catalog_detects_disabled_invalidation_trigger(self):
        from companies.management.commands.check_isolated_staging_v228 import index_trigger_catalog_ok
        self.assertTrue(index_trigger_catalog_ok())
        # Test DB only. DDL is transactional; restore explicitly as well.
        with connection.cursor() as cursor:
            cursor.execute('ALTER TABLE companies_company DISABLE TRIGGER jb_disc_dirty_v229_01')
        try:
            self.assertFalse(index_trigger_catalog_ok())
        finally:
            with connection.cursor() as cursor:
                cursor.execute('ALTER TABLE companies_company ENABLE TRIGGER jb_disc_dirty_v229_01')
        self.assertTrue(index_trigger_catalog_ok())
