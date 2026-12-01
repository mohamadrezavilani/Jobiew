"""Query-driven six-axis discovery must filter globally, not just the visible 24 cards."""
from unittest.mock import patch
from urllib.parse import urlencode

from django.contrib.auth import get_user_model
from django.test import TestCase, SimpleTestCase, override_settings
from django.http import QueryDict
from django.urls import reverse

from companies.discovery_v211 import (
    InvalidDiscoveryFilter, discovery_context, parse_discovery_filters,
    configured_live_release_scan_cap,
)
from companies.models import Company
from companies.public_scorecard_v210 import approved_ai_source, blank_source
from criteria_v2.models import CriteriaCompanyReleaseEvent
from criteria_v2.registry import axes_for
from criteria_v2.sufficiency_contract_v208 import make_sufficiency


class DiscoveryParsingV211Tests(SimpleTestCase):
    def setUp(self):
        self.work = axes_for('work')[0].key
        self.interview = axes_for('interview')[0].key

    def test_only_selected_kind_six_axis_filters_allowed(self):
        parsed = parse_discovery_filters(
            QueryDict('min_'+self.work+'=8&coverage=enough&family=tech_product_data&sort=ai_score'),
            'work')
        self.assertEqual(parsed['minimums'], {self.work: 8})
        self.assertEqual(parsed['coverage'], 'sufficient')
        self.assertEqual(parsed['sort'], 'ai_score')
        self.assertEqual(parsed['family'], 'tech_product_data')
        with self.assertRaises(InvalidDiscoveryFilter):
            parse_discovery_filters(QueryDict('min_'+self.work+'=5'), 'interview')
        with self.assertRaises(InvalidDiscoveryFilter):
            parse_discovery_filters(QueryDict('min_'+self.interview+'=5'), 'work')

    def test_invalid_family_count_number_duplicate_are_refused(self):
        invalid = (
            'min_'+self.work+'=0',
            'min_'+self.work+'=11',
            'min_'+self.work+'=abc',
            'min_'+self.work+'=6&min_'+self.work+'=9',
            'min_made_up=2',
            'family=imaginary',
            'coverage=unknown',
            'sort=users_score',
        )
        for query in invalid:
            with self.subTest(query=query), self.assertRaises(InvalidDiscoveryFilter):
                parse_discovery_filters(QueryDict(query), 'work')
        with self.assertRaises(InvalidDiscoveryFilter):
            parse_discovery_filters(QueryDict('family=tech_product_data'), 'interview')


@override_settings(DEBUG=True)
class DiscoveryV211IntegrationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.staff = get_user_model().objects.create_superuser(
            username='discovery-v211-staff', email='discovery-v211@example.test',
            password='test-only',
        )
        cls.companies = []
        for i in range(29):
            company = Company.objects.create(
                id=f'discovery-211-{i:02d}',
                display_name=f'شرکت تست {i:03d}', source_name='archive',
                source_url=f'https://example.test/discovery-v211/{i}',
            )
            cls.companies.append(company)
        cls.low, cls.high = cls.companies[0], cls.companies[-1]
        for company in (cls.low, cls.high):
            CriteriaCompanyReleaseEvent.objects.create(
                company=company, reviewer=cls.staff,
                decision='published', approved_runs={'1':'a'*64},
                note='ثبت صرفاً ساختگی برای شبیه‌سازی وضعیت انتشار در آزمون.',
            )

    def setUp(self):
        self.client.force_login(self.staff)
        self.url = reverse('home-v210-preview')
        self.flags = patch.dict('os.environ', {
            'JOBIEW_HOME_V210_PREVIEW_ENABLED':'1',
            'JOBIEW_HOMEPAGE_PREVIEW_ENABLED':'1',
        })
        self.axis = axes_for('work')[0].key

    def fake(self, company, kind, *, family=None):
        score = 8 if company.pk == self.high.pk else 6
        scope = make_sufficiency(kind, 1, [(1, axes_for(kind)[0].key, score)])
        scope['used_experience_count'] = 1
        ai = approved_ai_source(kind, {'has_scores': True, 'scope': scope})
        if family == 'tech_product_data' and company.pk != self.high.pk:
            ai = blank_source(kind)
        return {'company_id': company.pk, 'kind': kind,
                'job_family': family, 'sources': {'ai':ai, 'users':blank_source(kind)},
                'user_voting_available':False}

    def test_29th_company_matches_before_pagination_not_after(self):
        with self.flags, patch('companies.discovery_v211.release_flags_enabled', return_value=True), patch(
                'companies.discovery_v211.public_scorecard', side_effect=self.fake):
            response = self.client.get(self.url, {'min_'+self.axis:'8', 'sort':'name'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['page'].paginator.count, 1)
        self.assertEqual([card['company'].pk for card in response.context['cards']], [self.high.pk])
        self.assertContains(response, 'حداقل 8')
        self.assertNotContains(response, self.low.display_name)

    def test_no_data_filter_includes_unreleased_but_not_visible_scores(self):
        with self.flags, patch('companies.discovery_v211.release_flags_enabled', return_value=True), patch(
                'companies.discovery_v211.public_scorecard', side_effect=self.fake):
            response = self.client.get(self.url, {'coverage': 'none', 'sort':'name'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['page'].paginator.count, 27)
        self.assertNotContains(response, self.low.display_name)
        self.assertNotContains(response, self.high.display_name)

    def test_sorts_all_companies_by_released_ai_scores_and_nulls_last(self):
        with self.flags, patch('companies.discovery_v211.release_flags_enabled', return_value=True), patch(
                'companies.discovery_v211.public_scorecard', side_effect=self.fake):
            response = self.client.get(self.url, {'sort':'ai_score'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['page'].paginator.count, 29)
        self.assertEqual([x['company'].pk for x in response.context['cards'][:2]],
                         [self.high.pk, self.low.pk])
        self.assertEqual(response.context['sort'], 'ai_score')
        self.assertContains(response, 'بالاترین میانگین تحلیل متن‌ها')
        self.assertContains(response, '<option value="ai_score" selected>', html=False)

    def test_filtered_family_is_applied_to_all_scores_in_one_scope(self):
        with self.flags, patch('companies.discovery_v211.release_flags_enabled', return_value=True), patch(
                'companies.discovery_v211.public_scorecard', side_effect=self.fake) as scorecard:
            response = self.client.get(self.url, {
                'family': 'tech_product_data', 'min_'+self.axis: '8',
            })
        self.assertEqual(response.context['page'].paginator.count, 1)
        self.assertEqual(response.context['cards'][0]['company'].pk, self.high.pk)
        self.assertTrue(any(call.kwargs.get('family') == 'tech_product_data'
                            for call in scorecard.call_args_list))

    def test_invalid_filter_is_http_400_and_no_private_text_revealed(self):
        with self.flags:
            bad = self.client.get(self.url, {'min_'+self.axis: '999'})
            interview = self.client.get(self.url, {'mode':'interview', 'family':'tech_product_data'})
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(interview.status_code, 400)

    def test_public_home_route_is_unchanged_and_no_data_appears_by_default(self):
        with self.flags, patch.dict('os.environ', {'JOBIEW_HOMEPAGE_PUBLIC_ENABLED':'0'}):
            public = self.client.get(reverse('company-index'))
            preview = self.client.get(self.url)
        self.assertTemplateUsed(public, 'companies/index.html')
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview.context['page'].paginator.count, 29)
        self.assertContains(preview, 'امتیاز قابل انتشار ندارد')
        self.assertNotContains(preview, 'PRIVATE_SOURCE_BODY')

    def test_revocation_of_latest_release_removes_company_immediately(self):
        CriteriaCompanyReleaseEvent.objects.create(
            company=self.high, reviewer=self.staff, decision='held',
            approved_runs={},
            note='توقف انتشارِ آزمایشی با تصمیم بازبین برای کنترل فوری.',
        )
        with self.flags, patch('companies.discovery_v211.release_flags_enabled', return_value=True), patch(
                'companies.discovery_v211.public_scorecard', side_effect=self.fake):
            response = self.client.get(self.url, {'min_'+self.axis:'8'})
        self.assertEqual(response.context['page'].paginator.count, 0)

    def test_live_release_cap_fails_before_scanning_any_scores(self):
        """No partial/truncated matches and no 120 expensive reads before failure."""
        with (self.flags,
              patch.dict('os.environ', {'JOBIEW_DISCOVERY_MAX_LIVE_RELEASE_SCAN':'1'}),
              patch('companies.discovery_v211.release_flags_enabled', return_value=True),
              patch('companies.discovery_v211.public_scorecard') as scorecard):
            response = self.client.get(self.url, {'min_' + self.axis:'8'})
        self.assertEqual(response.status_code, 400)
        self.assertIn(b'Too many released companies', response.content)
        scorecard.assert_not_called()
        self.assertNotIn(b'PRIVATE_SOURCE_BODY', response.content)

    def test_live_scan_limit_rejects_invalid_or_unbounded_settings(self):
        for value in ('', '-1', '0', '2501', '1.5', 'bad'):
            with self.subTest(value=value), patch.dict('os.environ', {
                    'JOBIEW_DISCOVERY_MAX_LIVE_RELEASE_SCAN':value}):
                with self.assertRaises(InvalidDiscoveryFilter):
                    configured_live_release_scan_cap()
        with patch.dict('os.environ', {'JOBIEW_DISCOVERY_MAX_LIVE_RELEASE_SCAN':'2500'}):
            self.assertEqual(configured_live_release_scan_cap(), 2500)
        with patch.dict('os.environ', {'JOBIEW_DISCOVERY_MAX_LIVE_RELEASE_SCAN':'2'}):
            self.assertEqual(configured_live_release_scan_cap(), 2)

    def test_advanced_filters_skip_discarded_baseline_directory_pagination(self):
        """A real global search should paginate only its final result, not twice."""
        from django.core.paginator import Paginator
        from companies.homepage_preview_v219 import homepage_context
        original_get_page = Paginator.get_page
        calls = []

        def counted_get_page(instance, number):
            calls.append(number)
            return original_get_page(instance, number)

        with (self.flags,
              patch('companies.discovery_v211.release_flags_enabled', return_value=True),
              patch('companies.discovery_v211.public_scorecard', side_effect=self.fake),
              patch('django.core.paginator.Paginator.get_page', counted_get_page)):
            global_filter = self.client.get(self.url, {'min_' + self.axis: '8'})
            self.assertEqual(global_filter.status_code, 200)
            self.assertEqual(len(calls), 1)
            # Ordinary browsing still needs its one baseline directory page.
            calls.clear()
            normal = self.client.get(self.url)
            self.assertEqual(normal.status_code, 200)
            self.assertEqual(len(calls), 1)
        self.assertEqual(global_filter.context['page'].paginator.count, 1)
        self.assertEqual(normal.context['page'].paginator.count, 29)

    def test_score_sort_fails_budget_before_any_expensive_scoring(self):
        """A large directory must not trigger rights/score rechecks then 400."""
        with (self.flags,
              patch('companies.discovery_v211.MAX_FULL_AI_SORT', 12),
              patch('companies.discovery_v211.release_flags_enabled', return_value=True),
              patch('companies.discovery_v211.public_scorecard') as scorecard):
            for sort in ('ai_score', 'ai_count'):
                with self.subTest(sort=sort):
                    response = self.client.get(self.url, {'sort': sort})
                    self.assertEqual(response.status_code, 400)
                    self.assertIn(b'Too many companies to sort by scores',
                                  response.content)
        scorecard.assert_not_called()

    def test_sort_budget_only_applies_to_full_unfiltered_directory(self):
        # The smaller qualifying set must still be globally sorted, not
        # rejected because unrelated companies exist elsewhere.
        with (self.flags,
              patch('companies.discovery_v211.MAX_FULL_AI_SORT', 12),
              patch('companies.discovery_v211.release_flags_enabled', return_value=True),
              patch('companies.discovery_v211.public_scorecard',
                    side_effect=self.fake) as scorecard):
            response = self.client.get(self.url, {
                'sort': 'ai_score', 'min_' + self.axis: '8',
            })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['page'].paginator.count, 1)
        self.assertEqual(response.context['cards'][0]['company'].pk, self.high.pk)
        self.assertEqual(scorecard.call_count, 2)

    def test_default_browsing_checks_only_published_companies_on_current_page(self):
        # Twenty-nine directory rows; releases for #0 and #28 only.
        # Page one may verify #0, but must not query #28 until page two.
        with (self.flags,
              patch('companies.discovery_v211.release_flags_enabled', return_value=True),
              patch('companies.discovery_v211.public_scorecard',
                    side_effect=self.fake) as scorecard):
            first = self.client.get(self.url, {'sort': 'name'})
            self.assertEqual(first.status_code, 200)
            self.assertEqual(first.context['page'].paginator.count, 29)
            self.assertEqual(scorecard.call_count, 1)
            self.assertEqual(scorecard.call_args.args[0].pk, self.low.pk)
            second = self.client.get(self.url, {'sort': 'name', 'page': '2'})
            self.assertEqual(second.status_code, 200)
            self.assertEqual(scorecard.call_count, 2)
            self.assertEqual(scorecard.call_args.args[0].pk, self.high.pk)
            self.assertTrue(second.context['cards'][-1]['ai']['available'])
        self.assertEqual(len(first.context['cards']), 24)

    def test_empty_coverage_reuses_negative_verdict_and_never_rescans_cards(self):
        # Rechecking cards here could contradict the global coverage=none
        # result, incur N+1 DB reads, or expose a newly released score on
        # an explicitly scoreless result page.
        with (self.flags,
              patch('companies.discovery_v211.release_flags_enabled', return_value=True),
              patch('companies.discovery_v211.public_scorecard',
                    side_effect=self.fake) as scorecard):
            response = self.client.get(self.url, {'coverage': 'none', 'sort': 'name'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['page'].paginator.count, 27)
        self.assertEqual(scorecard.call_count, 2)
        self.assertEqual(len(response.context['cards']), 24)
        self.assertTrue(all(not card['ai']['available']
                            for card in response.context['cards']))
        self.assertNotContains(response, 'PRIVATE_SOURCE_BODY')

    def test_global_filter_and_ai_sort_do_not_rescan_visible_matches(self):
        with (self.flags,
              patch('companies.discovery_v211.release_flags_enabled', return_value=True),
              patch('companies.discovery_v211.public_scorecard',
                    side_effect=self.fake) as scorecard):
            filtered = self.client.get(self.url, {'min_'+self.axis: '8'})
            self.assertEqual(scorecard.call_count, 2)
            sorted_all = self.client.get(self.url, {'sort': 'ai_score'})
            self.assertEqual(scorecard.call_count, 4)
        self.assertEqual(filtered.context['page'].paginator.count, 1)
        self.assertEqual(filtered.context['cards'][0]['company'].pk, self.high.pk)
        self.assertEqual(sorted_all.context['page'].paginator.count, 29)
        self.assertEqual(sorted_all.context['cards'][0]['company'].pk, self.high.pk)
        self.assertEqual(sorted_all.context['cards'][1]['company'].pk, self.low.pk)
        self.assertFalse(sorted_all.context['cards'][2]['ai']['available'])
