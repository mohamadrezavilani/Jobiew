"""Compare companies with real released 6+6 only, never fabricate absent scores."""
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from companies.models import Company
from criteria_v2.registry import axes_for
from criteria_v2.sufficiency_contract_v208 import make_sufficiency
from criteria_v2.models import CriteriaAnalysis
from experiences.models import PublicExperience


class CompanyComparisonV210Tests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.companies = []
        for i, name in enumerate(('آزمون آلفا', 'آزمون بتا', 'آزمون گاما', 'آزمون دلتا'), 1):
            company = Company.objects.create(
                id=f'compare-v210-{i}', display_name=name,
                source_name='archive', source_url=f'https://example.test/compare-v210/{i}'
            )
            cls.companies.append(company)
        exp = PublicExperience.objects.create(
            company=cls.companies[0],
            source_kind='work', title='PRIVATE_COMPARE_TITLE',
            body='PRIVATE_COMPARE_TEXT', source_url='https://example.test/compare-v210-private',
            content_sha256='a' * 64,
        )
        CriteriaAnalysis.objects.create(
            experience=exp, criteria_version='work6_v2', source_content_sha256='a' * 64,
            model_name='private-test', prompt_version='v210-private',
            run_id='private-comparison-v210', review_status='pilot_unverified',
            raw_payload={'secret': 'PRIVATE_COMPARE_PAYLOAD'},
        )

    def url(self, *ids, kind='work', q=''):
        from urllib.parse import urlencode
        values = [('kind', kind)] + [('c', x) for x in ids]
        if q:
            values.append(('q', q))
        return reverse('company-compare') + '?' + urlencode(values)

    def test_start_page_allows_search_and_selection(self):
        start = self.client.get(reverse('company-compare'))
        self.assertEqual(start.status_code, 200)
        self.assertTemplateUsed(start, 'companies/compare_v210.html')
        self.assertContains(start, 'مقایسهٔ شرکت‌ها')
        self.assertContains(start, 'آزمون آلفا')
        self.assertContains(start, 'افزودن')
        first = self.client.get(self.url(self.companies[0].pk))
        self.assertContains(first, 'آزمون آلفا')
        self.assertContains(first, 'بدون امتیاز منتشرشده')
        self.assertNotContains(first, 'PRIVATE_COMPARE_TITLE')
        self.assertNotContains(first, 'PRIVATE_COMPARE_TEXT')
        self.assertNotContains(first, 'PRIVATE_COMPARE_PAYLOAD')
        self.assertIn('no-store', first['Cache-Control'])
        self.assertIn('noindex', first['X-Robots-Tag'])

    def test_two_companies_six_axes_and_absent_ratings_are_null(self):
        result = self.client.get(self.url(self.companies[0].pk, self.companies[1].pk))
        self.assertEqual(result.status_code, 200)
        self.assertEqual(len(result.context['rows']), 6)
        self.assertEqual(len(result.context['selected']), 2)
        self.assertEqual(result.context['selected'][0]['mean'], None)
        for row in result.context['rows']:
            self.assertEqual([cell['score'] for cell in row['cells']], [None, None])
        for axis in axes_for('work'):
            self.assertContains(result, axis.label)
        self.assertNotContains(result, 'PRIVATE_COMPARE_PAYLOAD')
        self.assertContains(result, 'امتیاز مستقیم کاربران')

    def test_selected_company_links_preserve_order_and_can_be_removed(self):
        selected = [self.companies[1].pk, self.companies[0].pk]
        result = self.client.get(self.url(*selected))
        self.assertEqual([e['company'].pk for e in result.context['selected']], selected)
        remove_url = result.context['selected'][0]['remove_url']
        after = self.client.get(remove_url)
        self.assertEqual(len(after.context['selected']), 1)
        self.assertEqual(after.context['selected'][0]['company'].pk, selected[1])
        self.assertNotContains(after, 'PRIVATE_COMPARE_TEXT')

    def test_approved_mocked_public_scopes_display_only_released_numeric(self):
        k = axes_for('work')[0].key
        s1 = make_sufficiency('work', 2, [(1, k, 7), (2, k, 8)])
        s2 = make_sufficiency('work', 1, [(3, k, 9)])
        def public_state(company):
            scope = s1 if company.pk == self.companies[0].pk else s2
            return {'visible_now': True,
                    'visible': {'work': {'has_scores': True, 'scope': scope},
                                'interview': None}}
        with patch('criteria_v2.publication_state_v231.company_publication_state',
                   side_effect=public_state):
            r = self.client.get(self.url(self.companies[0].pk, self.companies[1].pk))
        self.assertEqual(r.status_code, 200)
        self.assertEqual([e['mean'] for e in r.context['selected']], [7.5, 9.0])
        self.assertEqual([c['count'] for c in r.context['rows'][0]['cells']], [2, 1])
        self.assertContains(r, 'اطلاعات ناقص')
        self.assertNotContains(r, 'PRIVATE_COMPARE_TEXT')

    def test_interview_kind_keeps_distinct_dimensions(self):
        r = self.client.get(self.url(self.companies[0].pk, kind='interview'))
        self.assertEqual(len(r.context['rows']), 6)
        self.assertContains(r, axes_for('interview')[0].label)
        self.assertNotContains(r, axes_for('work')[0].label)

    def test_invalid_requests_are_safe_and_read_only(self):
        names = [item.pk for item in self.companies]
        self.assertEqual(self.client.get(self.url(*names)).status_code, 400)
        self.assertEqual(self.client.get(self.url(names[0], names[0])).status_code, 400)
        self.assertEqual(self.client.get(self.url('nonexistent-v210')).status_code, 404)
        self.assertEqual(self.client.get(self.url(kind='invalid')).status_code, 400)
        self.assertEqual(self.client.get(self.url('')).status_code, 400)
        self.assertEqual(self.client.post(reverse('company-compare'), {}).status_code, 405)
        self.assertEqual(self.client.head(reverse('company-compare')).status_code, 200)

    def test_search_is_normalized_and_keeps_comparison_choices(self):
        first = self.companies[0].pk
        r = self.client.get(self.url(first, q='ازمون بتا'))
        self.assertEqual(r.status_code, 200)
        self.assertEqual([option['company'].pk for option in r.context['options']],
                         [self.companies[1].pk])
        self.assertIn('c=', r.context['options'][0]['add_url'])
        self.assertIn('q=', r.context['options'][0]['add_url'])


    def test_work_family_scope_is_shared_and_preserved_by_navigation(self):
        from urllib.parse import parse_qs, urlsplit
        from companies.public_scorecard_v210 import blank_source
        first, second = (c.pk for c in self.companies[:2])
        family = 'tech_product_data'
        def scorecard(company, kind, *, family=None):
            return {'sources': {'ai': blank_source(kind)}}
        with patch('companies.compare_v210.public_scorecard', side_effect=scorecard) as lookup:
            response = self.client.get(self.url(first, second) + '&family=' + family + '&q=آزمون')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['family'], family)
        self.assertEqual([call.kwargs['family'] for call in lookup.call_args_list], [family, family])
        self.assertEqual([call.args[1] for call in lookup.call_args_list], ['work', 'work'])
        for link in (response.context['selected'][0]['remove_url'],
                     response.context['choose_work_url'],
                     response.context['options'][0]['add_url']):
            query = parse_qs(urlsplit(link).query)
            self.assertEqual(query['family'], [family])
            self.assertEqual(query['q'], ['آزمون'])
        interview = self.client.get(response.context['choose_interview_url'])
        self.assertEqual(interview.status_code, 200)
        self.assertIsNone(interview.context['family'])
        self.assertNotContains(interview, 'comparison-family-select')
        self.assertEqual(len(interview.context['selected']), 2)

    def test_invalid_family_is_rejected_before_any_score_lookup(self):
        first = self.companies[0].pk
        with patch('companies.compare_v210.public_scorecard') as lookup:
            for query in ('&family=unknown', '&family=wrong',
                          '&family=tech_product_data&family=customer_support'):
                self.assertEqual(self.client.get(self.url(first) + query).status_code, 400)
            self.assertEqual(self.client.get(self.url(first, kind='interview') +
                             '&family=tech_product_data').status_code, 400)
            lookup.assert_not_called()
