"""Public scorecard contract: no leak, no invented users, no mixed-source filters."""
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from companies.models import Company
from companies.public_scorecard_v210 import (
    approved_ai_source, blank_source, company_matches, public_scorecard,
    source_matches,
)
from criteria_v2.registry import axes_for
from criteria_v2.sufficiency_contract_v208 import make_sufficiency
from criteria_v2.models import CriteriaAnalysis
from experiences.models import PublicExperience


def sample_summary(kind, dimension_rows, *, threshold=6):
    scope = make_sufficiency(kind, len({row[0] for row in dimension_rows}),
                             dimension_rows, threshold=threshold)
    return {'has_scores': scope['has_scores'], 'scope': scope}


class PublicScorecardPureV210Tests(SimpleTestCase):
    def setUp(self):
        self.kind = 'work'
        self.keys = [axis.key for axis in axes_for(self.kind)]

    def test_zero_one_five_six_and_null_not_zero(self):
        key = self.keys[0]
        blank = approved_ai_source(self.kind, sample_summary(self.kind, []))
        self.assertFalse(blank['available'])
        self.assertIsNone(blank['axes'][0]['score'])
        self.assertEqual(blank['axes'][0]['sufficiency'], 'insufficient')
        self.assertFalse(blank['full_coverage'])
        for n, status in ((1, 'partial'), (5, 'partial'), (6, 'sufficient')):
            with self.subTest(n=n):
                rows = [(i, key, 8) for i in range(1, n + 1)]
                data = approved_ai_source(self.kind, sample_summary(self.kind, rows))
                self.assertEqual(data['axes'][0]['score'], 8)
                self.assertEqual(data['axes'][0]['count'], n)
                self.assertEqual(data['axes'][0]['sufficiency'], status)
                self.assertIsNone(data['axes'][1]['score'])
                self.assertEqual(data['axes'][1]['count'], 0)

    def test_per_axis_sufficiency_not_based_on_company_total(self):
        rows = [(i, self.keys[0], 7) for i in range(1, 7)]
        rows += [(1, self.keys[1], 3)]
        data = approved_ai_source('work', sample_summary('work', rows))
        self.assertEqual(data['axes'][0]['sufficiency'], 'sufficient')
        self.assertEqual(data['axes'][1]['sufficiency'], 'partial')
        self.assertFalse(data['all_sufficient'])
        self.assertFalse(data['full_coverage'])

    def test_all_six_axes_with_one_text_is_full_but_not_sufficient(self):
        rows = [(1, key, 7) for key in self.keys]
        source = approved_ai_source('work', sample_summary('work', rows))
        self.assertTrue(source['full_coverage'])
        self.assertFalse(source['all_sufficient'])

    def test_source_conditions_cannot_be_combined_from_ai_and_users(self):
        ai = approved_ai_source('work', sample_summary('work', [(1, self.keys[0], 8)]))
        users = approved_ai_source('work', sample_summary('work', [(2, self.keys[1], 9)]))
        combined = {'kind': 'work', 'sources': {'ai': ai, 'users': users}}
        self.assertFalse(company_matches(combined, {self.keys[0]: 8, self.keys[1]: 9}))
        self.assertTrue(company_matches(combined, {self.keys[0]: 8}))
        self.assertTrue(company_matches(combined, {self.keys[1]: 9}))
        self.assertFalse(company_matches(combined, {self.keys[0]: 9}))
        self.assertFalse(company_matches(combined, {self.keys[2]: 1}))

    def test_missing_data_coverage_never_becomes_zero_score(self):
        empty = {'kind': 'work', 'sources': {'ai': blank_source('work'), 'users': blank_source('work')}}
        self.assertTrue(company_matches(empty, {}))  # still present in directory
        self.assertTrue(company_matches(empty, {}, coverage='none'))
        self.assertFalse(company_matches(empty, {self.keys[0]: 1}))
        partial = approved_ai_source('work', sample_summary('work', [(1, self.keys[0], 8)]))
        data = {'kind': 'work', 'sources': {'ai': partial, 'users': blank_source('work')}}
        self.assertFalse(company_matches(data, {}, coverage='none'))
        self.assertTrue(company_matches(data, {}, coverage='partial'))
        self.assertFalse(company_matches(data, {}, coverage='sufficient'))

    def test_score_filter_validates_axis_and_range(self):
        example = approved_ai_source('work', sample_summary('work', [(1, self.keys[0], 8)]))
        for invalid in ({'foreign_axis': 1}, {self.keys[0]: 0},
                        {self.keys[0]: 11}, {self.keys[0]: True}):
            with self.assertRaises(ValueError):
                source_matches(example, 'work', invalid)
        with self.assertRaises(ValueError):
            source_matches(example, 'work', {}, coverage='unsupported')
        self.assertFalse(source_matches(example, 'interview', {}))
        self.assertFalse(approved_ai_source('interview', sample_summary('work', [(1, self.keys[0], 8)]))['available'])

    def test_malformed_private_like_payload_cannot_be_exposed(self):
        for bad in ({'has_scores': True, 'scope': {'source_kind': 'work', 'axes': []}},
                    {'has_scores': True, 'scope': {'source_kind': 'work', 'axes': [{'key': 'secret', 'score': 9}]}},
                    {'has_scores': False, 'scope': {'secret': 'PRIVATE'}}):
            self.assertFalse(approved_ai_source('work', bad)['available'])


class PublicScorecardEndpointV210Tests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            id='scorecard-v210', source_url='https://example.test/scorecard-v210',
            source_name='test', display_name='شرکت آزمایشی امتیاز عمومی',
        )
        exp = PublicExperience.objects.create(
            company=cls.company, source_url='https://example.test/private-v210',
            source_kind='work', title='PRIVATE_TITLE_V210',
            body='PRIVATE_BODY_V210', content_sha256='a' * 64,
        )
        CriteriaAnalysis.objects.create(
            experience=exp, criteria_version='work6_v2',
            source_content_sha256='a' * 64,
            model_name='private-test', prompt_version='checkpoint-v210',
            run_id='private-scorecard-v210', review_status='pilot_unverified',
            raw_payload={'engine': 'jobiew_gpt6_private_checkpoint_v218',
                         'secret': 'PRIVATE_PAYLOAD_V210'},
        )

    def url(self, kind='work'):
        return reverse('public-company-scorecard', args=[self.company.pk]) + '?kind=' + kind

    def test_no_release_means_all_axes_are_null_and_private_data_absent(self):
        response = self.client.get(self.url())
        self.assertEqual(response.status_code, 200)
        self.assertIn('no-store', response['Cache-Control'])
        data = response.json()
        self.assertFalse(data['sources']['ai']['available'])
        self.assertFalse(data['sources']['users']['available'])
        self.assertFalse(data['user_voting_available'])
        self.assertEqual(len(data['sources']['ai']['axes']), 6)
        self.assertTrue(all(axis['score'] is None for axis in data['sources']['ai']['axes']))
        for forbidden in ('PRIVATE_TITLE_V210', 'PRIVATE_BODY_V210',
                          'PRIVATE_PAYLOAD_V210', 'evidence', 'source_url', 'run_id'):
            self.assertNotIn(forbidden, response.content.decode('utf8'))

    def test_approved_scope_can_only_reveal_numeric_public_summary(self):
        key = axes_for('work')[0].key
        summary = sample_summary('work', [(1, key, 7), (2, key, 8)])
        with patch('criteria_v2.publication_state_v231.company_publication_state',
                   return_value={'visible_now': True,
                                 'visible': {'work': summary, 'interview': None}}):
            response = self.client.get(self.url())
        self.assertEqual(response.status_code, 200)
        ai = response.json()['sources']['ai']
        self.assertTrue(ai['available'])
        self.assertEqual(ai['axes'][0]['count'], 2)
        self.assertEqual(ai['axes'][0]['score'], 7.5)
        self.assertEqual(ai['axes'][0]['sufficiency'], 'partial')
        self.assertFalse(response.json()['sources']['users']['available'])

    def test_kind_methods_and_missing_company(self):
        self.assertEqual(self.client.get(self.url('interview')).status_code, 200)
        self.assertEqual(self.client.get(self.url('unknown')).status_code, 400)
        self.assertEqual(self.client.head(self.url()).status_code, 200)
        self.assertEqual(self.client.post(self.url(), {}).status_code, 405)
        self.assertEqual(self.client.get(reverse('public-company-scorecard',
                                                   args=['nonexistent-company'])).status_code, 404)
