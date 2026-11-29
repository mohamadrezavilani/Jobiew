"""Default-off candidate public design; never exposes staff history."""
from unittest.mock import patch
from django.test import TestCase, override_settings
from django.urls import reverse
from companies.models import Company
from criteria_v2.models import CriteriaAnalysis
from experiences.models import PublicExperience


@override_settings(DEBUG=True)
class PublicDesignV236Tests(TestCase):
    def setUp(self):
        self.company = Company.objects.create(id='v236-public-company', display_name='شرکت آزمون',
            source_name='test', source_url='https://example.test/v236')
        experience = PublicExperience.objects.create(company=self.company, source_kind='work',
            title='V236_PRIVATE_TITLE', body='V236_PRIVATE_BODY',
            source_url='https://example.test/v236-source', content_sha256='a'*64)
        CriteriaAnalysis.objects.create(experience=experience, criteria_version='work6_v2',
            source_content_sha256='a'*64, model_name='private', prompt_version='v236',
            run_id='v236-private', review_status='pilot_unverified',
            raw_payload={'V236_PRIVATE_SCORE': 9})
        self.flags = {'JOBIEW_PUBLIC_DESIGN_V236_ENABLED':'1',
                      'JOBIEW_HOMEPAGE_PUBLIC_ENABLED':'1',
                      'JOBIEW_STAGING_RELEASED_AI_PREVIEW_ENABLED':'0',
                      'JOBIEW_DISCOVERY_INDEX_V229_ENABLED':'0',
                      'JOBIEW_DUAL6_PUBLICATION_ENABLED':'0',
                      'JOBIEW_COMPANY_V210_PREVIEW_ENABLED':'1',
                      'JOBIEW_VOTE_V216_PREVIEW_ENABLED':'1'}
        self.home = reverse('company-index')
        self.profile = reverse('company-detail', args=[self.company.pk])

    def test_switch_off_preserves_existing_templates(self):
        with patch.dict('os.environ', {**self.flags, 'JOBIEW_PUBLIC_DESIGN_V236_ENABLED':'0'}):
            self.assertTemplateUsed(self.client.get(self.home), 'companies/homepage_preview_v219.html')
            self.assertTemplateUsed(self.client.get(self.profile), 'companies/detail.html')
        with patch.dict('os.environ', {**self.flags, 'JOBIEW_HOMEPAGE_PUBLIC_ENABLED':'0'}):
            self.assertTemplateUsed(self.client.get(self.home), 'companies/index.html')

    def test_anonymous_candidate_uses_public_routes_and_never_reads_staff_history(self):
        with patch.dict('os.environ', self.flags), patch(
                'companies.profile_v210.staff_observed_history', side_effect=AssertionError('private history')):
            home = self.client.get(self.home)
            profile = self.client.get(self.profile)
            archive = self.client.get(self.profile, {'tab':'work'})
            self.assertEqual(self.client.head(self.home).status_code, 200)
            self.assertEqual(self.client.post(self.home).status_code, 405)
        self.assertTemplateUsed(home, 'companies/home_v210.html')
        self.assertTemplateUsed(profile, 'companies/profile_v210.html')
        self.assertTemplateUsed(archive, 'companies/detail.html')
        self.assertContains(home, 'action="/"')
        self.assertContains(profile, 'action="' + self.profile + '"')
        self.assertContains(profile, '?tab=work')
        for response in (home, profile):
            for secret in ('V236_PRIVATE_TITLE', 'V236_PRIVATE_BODY', 'V236_PRIVATE_SCORE',
                           'staff-history-json-v222', '/internal/companies/', '/internal/home-v210-preview/'):
                self.assertNotContains(response, secret)
            self.assertIn('no-store', response['Cache-Control'])
            self.assertIn('noindex', response['X-Robots-Tag'])

    def test_staging_index_or_staging_real_scores_switch_blocks_public_candidate(self):
        for key in ('JOBIEW_DISCOVERY_INDEX_V229_ENABLED', 'JOBIEW_STAGING_RELEASED_AI_PREVIEW_ENABLED'):
            with patch.dict('os.environ', {**self.flags, key:'1'}):
                self.assertTemplateUsed(self.client.get(self.home), 'companies/homepage_preview_v219.html')
                self.assertTemplateUsed(self.client.get(self.profile), 'companies/detail.html')

    def test_bad_filter_returns_safe_recovery_page(self):
        with patch.dict('os.environ', self.flags):
            r = self.client.get(self.home, {'sort':'unknown'})
        self.assertContains(r, 'بازگشت به جست‌وجو', status_code=400)
        self.assertIn('no-store', r['Cache-Control'])
