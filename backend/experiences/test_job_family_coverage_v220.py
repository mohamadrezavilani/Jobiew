"""Taxonomy readiness counts only current, human-reviewed work decisions."""
from django.contrib.auth import get_user_model
from django.test import TestCase

from companies.models import Company
from experiences.job_families_v211 import job_title_digest
from experiences.job_family_coverage_v220 import audited_family_coverage
from experiences.models import PublicExperience, ExperienceJobFamilyEvent


class AuditedFamilyCoverageV220Tests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            id='family-coverage-220',
            display_name='شرکت نمونه پوشش شغلی',
            source_name='test', source_url='https://example.test/family220',
        )
        cls.other = Company.objects.create(
            id='family-coverage-other',
            display_name='شرکت دیگر پوشش شغلی',
            source_name='test', source_url='https://example.test/family220other',
        )
        cls.reviewer = get_user_model().objects.create_user(
            username='family-v220-reviewer', password='unit-test-only',
        )
        cls.exps = []
        for n in range(6):
            cls.exps.append(PublicExperience.objects.create(
                company=cls.company,
                source_url=f'https://example.test/family220/work/{n}',
                source_kind='work',
                title=f'PRIVATE_FAMILY_TITLE_{n}',
                body=f'PRIVATE_FAMILY_BODY_{n}',
                job_title=f'عنوان شغلی {n}',
                content_sha256=('%064x' % (n + 1)),
            ))
        cls.interview = PublicExperience.objects.create(
            company=cls.company, source_url='https://example.test/family220/interview',
            source_kind='interview', title='PRIVATE_INTERVIEW',
            content_sha256='d'*64,
        )
        cls.other_work = PublicExperience.objects.create(
            company=cls.other, source_url='https://example.test/family220other/work',
            source_kind='work', title='PRIVATE_OTHER_COMPANY',
            job_title='کارشناس عملیات', content_sha256='e'*64,
        )

    def event(self, exp, family):
        return ExperienceJobFamilyEvent.objects.create(
            experience=exp, reviewer=self.reviewer, family=family,
            source_content_sha256=exp.content_sha256,
            job_title_sha256=job_title_digest(exp.job_title),
            reason='دلیل بررسی انسان برای انتساب این حوزهٔ شغلی ثبت شده است.',
        )

    def test_no_events_means_no_inferred_family_even_with_job_title(self):
        result = audited_family_coverage(company=self.company)
        self.assertEqual(result['total_work_experiences'], 6)
        self.assertEqual(result['never_reviewed_count'], 6)
        self.assertEqual(result['current_reviewed_family_count'], 0)
        self.assertEqual(result['explicit_unknown_count'], 0)
        self.assertEqual(sum(result['by_family'].values()), 0)
        self.assertNotIn('PRIVATE_INTERVIEW', str(result))
        self.assertNotIn('PRIVATE_FAMILY_BODY', str(result))

    def test_latest_review_unknown_stale_and_reassignment_not_double_counted(self):
        self.event(self.exps[0], 'tech_product_data')
        self.event(self.exps[1], 'sales_marketing')
        self.event(self.exps[2], 'tech_product_data')
        self.event(self.exps[2], 'unknown')
        self.event(self.exps[3], 'tech_product_data')
        PublicExperience.objects.filter(pk=self.exps[3].pk).update(
            job_title='عنوان از زمان تصمیم تغییر کرده')
        self.event(self.exps[4], 'customer_support')
        PublicExperience.objects.filter(pk=self.exps[4].pk).update(
            content_sha256='f'*64)
        self.event(self.exps[5], 'tech_product_data')
        self.event(self.exps[5], 'operations_execution')
        result = audited_family_coverage(company=self.company)
        self.assertEqual(result['current_reviewed_family_count'], 3)
        self.assertEqual(result['stale_decision_count'], 2)
        self.assertEqual(result['explicit_unknown_count'], 1)
        self.assertEqual(result['never_reviewed_count'], 0)
        self.assertEqual(result['by_family']['tech_product_data'], 1)
        self.assertEqual(result['by_family']['sales_marketing'], 1)
        self.assertEqual(result['by_family']['operations_execution'], 1)
        self.assertEqual(result['by_family']['customer_support'], 0)
        self.assertEqual(result['current_reviewed_listable_metadata_count'], 3)

    def test_listable_is_not_score_publication_and_never_counts_duplicates(self):
        self.event(self.exps[0], 'tech_product_data')
        self.event(self.exps[1], 'tech_product_data')
        self.event(self.exps[2], 'tech_product_data')
        PublicExperience.objects.filter(pk=self.exps[1].pk).update(
            independence_status='duplicate')
        PublicExperience.objects.filter(pk=self.exps[2].pk).update(
            copyright_review='blocked')
        result = audited_family_coverage(company=self.company)
        self.assertEqual(result['by_family']['tech_product_data'], 3)
        self.assertEqual(result['listable_metadata_by_family']['tech_product_data'], 1)
        self.assertEqual(result['current_reviewed_listable_metadata_count'], 1)
        self.assertFalse(result['source_independence_verified'])
        self.assertFalse(result['score_publication_proven'])

    def test_company_scope_and_interview_never_mixed(self):
        self.event(self.exps[0], 'tech_product_data')
        self.event(self.other_work, 'operations_execution')
        per_company = audited_family_coverage(company=self.company)
        self.assertEqual(per_company['total_work_experiences'], 6)
        self.assertEqual(per_company['current_reviewed_family_count'], 1)
        self.assertEqual(per_company['by_family']['operations_execution'], 0)
        global_counts = audited_family_coverage()
        self.assertEqual(global_counts['total_work_experiences'], 7)
        self.assertEqual(global_counts['current_reviewed_family_count'], 2)
        self.assertEqual(global_counts['by_family']['operations_execution'], 1)
        self.assertFalse(global_counts['contains_titles_or_source_text'])
