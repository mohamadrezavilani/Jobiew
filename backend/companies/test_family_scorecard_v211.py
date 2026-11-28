"""Work-family scorecard must be an intersection of human scope and live public approvals."""
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from companies.models import Company
from companies.public_scorecard_v210 import public_scorecard
from criteria_v2.registry import axes_for
from experiences.job_families_v211 import job_title_digest
from experiences.models import PublicExperience, ExperienceJobFamilyEvent


class FamilyPublicScorecardV211Tests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            id='family-public-v211', source_url='https://example.test/family-public',
            source_name='archive', display_name='شرکت دسته‌بندی آزمایشی',
            identity_status='verified', tech_status='verified',
        )
        cls.reviewer = get_user_model().objects.create_user(
            username='family-public-reviewer', password='test-only-password',
        )
        cls.exps = []
        for i in range(7):
            exp = PublicExperience.objects.create(
                company=cls.company,
                source_url=f'https://example.test/family-public-{i}',
                source_kind='work',
                title=f'PRIVATE_FAMILY_TITLE_{i}',
                job_title=f'مهندس {i}',
                body=f'PRIVATE_FAMILY_BODY_{i}',
                content_sha256=str(i + 1) * 64,
            )
            cls.exps.append(exp)

    def assign(self, exp, family='tech_product_data'):
        return ExperienceJobFamilyEvent.objects.create(
            experience=exp, reviewer=self.reviewer, family=family,
            source_content_sha256=exp.content_sha256,
            job_title_sha256=job_title_digest(exp.job_title),
            reason='بررسی انسانی معتبر برای آزمون خانوادهٔ شغلی صورت گرفته است.',
        )

    def released(self, active=True):
        return {'visible_now': active,
                'visible': {
                    'work': {'has_scores': active},
                    'interview': None,
                }}

    def test_no_public_release_never_scans_private_numeric_rows(self):
        self.assign(self.exps[0])
        with patch('companies.family_scorecard_v211.company_publication_state',
                   return_value=self.released(False)), patch(
            'companies.family_scorecard_v211._approved_dimension_rows',
            side_effect=AssertionError('Never read scores without release'),
        ):
            result = public_scorecard(self.company, 'work', family='tech_product_data')
        self.assertFalse(result['sources']['ai']['available'])
        self.assertEqual(result['sources']['ai']['coverage_count'], 0)
        self.assertIsNone(result['sources']['ai']['axes'][0]['score'])

    def test_family_means_rescoped_aggregate_not_global_mean(self):
        first = self.assign(self.exps[0])
        self.assign(self.exps[1], 'customer_support')
        key = axes_for('work')[0].key
        rows = [(self.exps[0].pk, key, 9),
                (self.exps[1].pk, key, 2)]
        with patch('companies.family_scorecard_v211.company_publication_state',
                   return_value=self.released()), patch(
            'companies.family_scorecard_v211._approved_dimension_rows',
            return_value=rows,
        ):
            scored = public_scorecard(self.company, 'work', family='tech_product_data')
        ai = scored['sources']['ai']
        self.assertEqual(ai['axes'][0]['score'], 9)
        self.assertEqual(ai['axes'][0]['count'], 1)
        self.assertEqual(ai['coverage_count'], 1)
        self.assertEqual(ai['axes'][0]['sufficiency'], 'partial')
        self.assertIsNone(ai['axes'][1]['score'])
        self.assertNotIn('PRIVATE_FAMILY_BODY', str(scored))

    def test_six_reviewed_experiences_mark_axis_sufficient(self):
        for exp in self.exps[:6]:
            self.assign(exp)
        key = axes_for('work')[0].key
        rows = [(exp.pk, key, 7) for exp in self.exps]
        with patch('companies.family_scorecard_v211.company_publication_state',
                   return_value=self.released()), patch(
            'companies.family_scorecard_v211._approved_dimension_rows',
            return_value=rows,
        ):
            ai = public_scorecard(self.company, 'work', family='tech_product_data')['sources']['ai']
        self.assertEqual(ai['axes'][0]['count'], 6)
        self.assertEqual(ai['axes'][0]['sufficiency'], 'sufficient')
        self.assertEqual(ai['coverage_count'], 6)

    def test_unknown_or_stale_classification_removes_only_scoped_score(self):
        self.assign(self.exps[0])
        key = axes_for('work')[0].key
        with patch('companies.family_scorecard_v211.company_publication_state',
                   return_value=self.released()), patch(
            'companies.family_scorecard_v211._approved_dimension_rows',
            return_value=[(self.exps[0].pk, key, 9)],
        ):
            yes = public_scorecard(self.company, 'work', family='tech_product_data')
            PublicExperience.objects.filter(pk=self.exps[0].pk).update(job_title='تغییر کرده')
            no = public_scorecard(self.company, 'work', family='tech_product_data')
        self.assertTrue(yes['sources']['ai']['available'])
        self.assertFalse(no['sources']['ai']['available'])

    def test_public_endpoint_rejects_interview_or_unknown_family(self):
        endpoint = reverse('public-company-scorecard', args=[self.company.pk])
        self.assertEqual(self.client.get(endpoint+'?kind=work&family=invalid').status_code, 400)
        self.assertEqual(self.client.get(
            endpoint+'?kind=interview&family=tech_product_data').status_code, 400)
        response = self.client.get(endpoint+'?kind=work&family=tech_product_data')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['job_family'], 'tech_product_data')
        for secret in ('PRIVATE_FAMILY_BODY', 'PRIVATE_FAMILY_TITLE', 'evidence', 'reviewer'):
            self.assertNotIn(secret, response.content.decode('utf8'))
