"""Private redesign smoke tests: real company rows, revocable public scores, verified map."""
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.test import TestCase, override_settings
from django.urls import reverse

from companies.models import Company
from criteria_v2.models import CriteriaAnalysis
from experiences.models import PublicExperience


@override_settings(DEBUG=True)
class HomepageV210PreviewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            id='v210-real-row', display_name='شرکت واقعی آزمون v210',
            source_name='source', source_url='https://example.test/v210-company',
            source_work_count=48,
        )
        exp = PublicExperience.objects.create(
            company=cls.company, source_url='https://example.test/v210-source',
            source_kind='work', title='PRIVATE_V210_TITLE',
            body='PRIVATE_V210_REVIEW_TEXT', content_sha256='a' * 64,
        )
        CriteriaAnalysis.objects.create(
            experience=exp, criteria_version='work6_v2', source_content_sha256='a' * 64,
            model_name='unreviewed-private', prompt_version='v210-test',
            run_id='v210-private-score', review_status='pilot_unverified',
            raw_payload={'secret': 'PRIVATE_V210_SCORE_PAYLOAD'},
        )
        cls.staff = get_user_model().objects.create_superuser(
            username='v210-preview-staff', email='v210-preview@example.test',
            password='unused-test-password',
        )
        cls.regular = get_user_model().objects.create_user(
            username='v210-regular', password='unused-test-password',
        )

    def test_disabled_by_default_and_staff_is_required(self):
        url = reverse('home-v210-preview')
        self.client.force_login(self.staff)
        with patch.dict('os.environ', {'JOBIEW_HOME_V210_PREVIEW_ENABLED': '0'}):
            self.assertEqual(self.client.get(url).status_code, 404)
        flags = {'JOBIEW_HOME_V210_PREVIEW_ENABLED': '1',
                 'JOBIEW_HOMEPAGE_PREVIEW_ENABLED': '1'}
        self.client.logout()
        with patch.dict('os.environ', flags):
            self.assertEqual(self.client.get(url).status_code, 403)
            self.client.force_login(self.regular)
            self.assertEqual(self.client.get(url).status_code, 403)
            self.client.force_login(self.staff)
            self.assertEqual(self.client.get(url).status_code, 200)

    def test_real_rows_only_and_private_data_remains_private(self):
        self.client.force_login(self.staff)
        with patch.dict('os.environ', {
            'JOBIEW_HOME_V210_PREVIEW_ENABLED': '1',
            'JOBIEW_HOMEPAGE_PREVIEW_ENABLED': '1',
        }):
            response = self.client.get(reverse('home-v210-preview'))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'companies/home_v210.html')
        self.assertContains(response, 'شرکت واقعی آزمون v210')
        self.assertContains(response, 'امتیاز قابل انتشار ندارد')
        self.assertContains(response, 'هنوز در دسترس نیست')
        self.assertContains(response, '1 تجربهٔ کاری قابل فهرست')
        for forbidden in ('PRIVATE_V210_TITLE', 'PRIVATE_V210_REVIEW_TEXT',
                          'PRIVATE_V210_SCORE_PAYLOAD', 'unreviewed-private',
                          'demo_nova', 'demo_rasta', 'نواپرداز (فرضی)',
                          'previewScores', 'نمرهٔ نمایشی'):
            self.assertNotContains(response, forbidden)
        self.assertIn('no-store', response['Cache-Control'])
        self.assertIn('noindex', response['X-Robots-Tag'])
        self.assertIn("frame-ancestors 'none'", response['Content-Security-Policy'])
        self.assertContains(response, 'home_v210.css')
        self.assertContains(response, 'home_v210.js')

    def test_work_interview_search_and_filters_share_existing_queryset_rules(self):
        self.client.force_login(self.staff)
        url = reverse('home-v210-preview')
        with patch.dict('os.environ', {
            'JOBIEW_HOME_V210_PREVIEW_ENABLED': '1',
            'JOBIEW_HOMEPAGE_PREVIEW_ENABLED': '1',
        }):
            work = self.client.get(url, {'mode': 'work', 'has_records': '1'})
            interview = self.client.get(url, {'mode': 'interview', 'has_records': '1'})
            missing = self.client.get(url, {'q': 'ناشناختهٔ تست'})
        self.assertContains(work, 'شرکت واقعی آزمون v210')
        self.assertNotContains(interview, 'شرکت واقعی آزمون v210')
        self.assertContains(missing, 'شرکتی با این جست‌وجو و فیلتر پیدا نشد')

    def test_public_homepage_not_modified_by_preview_flag(self):
        with patch.dict('os.environ', {
            'JOBIEW_HOME_V210_PREVIEW_ENABLED': '1',
            'JOBIEW_HOMEPAGE_PUBLIC_ENABLED': '0',
        }):
            response = self.client.get(reverse('company-index'))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'companies/index.html')

    def test_static_assets_have_no_embedded_fixtures_or_font_binaries(self):
        for resource in ('companies/css/home_v210.css', 'companies/js/home_v210.js'):
            path = finders.find(resource)
            self.assertTrue(path)
            content = Path(path).read_text(encoding='utf8')
            self.assertNotIn('data:font/woff2;base64', content)
            for item in ('previewScores', 'companyScenarioMocks', 'demo_nova',
                         'jobiew_company_standalone.html'):
                self.assertNotIn(item, content)
        js = Path(finders.find('companies/js/home_v210.js')).read_text(encoding='utf8')
        self.assertIn('body.dataset.geojsonUrl', js)
        self.assertIn('maplibre', js.lower())

    def test_remove_one_filter_preserves_other_normalized_conditions(self):
        from urllib.parse import parse_qs
        from criteria_v2.registry import axes_for
        axis = 'min_' + axes_for('work')[0].key
        self.client.force_login(self.staff)
        with patch.dict('os.environ', {
            'JOBIEW_HOME_V210_PREVIEW_ENABLED': '1',
            'JOBIEW_HOMEPAGE_PREVIEW_ENABLED': '1',
            'JOBIEW_DUAL6_PUBLICATION_ENABLED': '0',
            'JOBIEW_COMPANY_V210_PREVIEW_ENABLED': '1',
        }):
            response = self.client.get(reverse('home-v210-preview'), {
                'mode': 'work', 'sort': 'name', 'q': 'شرکت',
                'has_records': '1', 'verified': '1', axis: '8',
                'coverage': 'partial', 'page': '4', 'unexpected': 'private',
            })
            self.assertEqual(response.status_code, 200)
            chips = response.context['active_filters']
            self.assertEqual(response.context['filter_active_count'], 4)
            removal = [parse_qs(chip['query']) for chip in chips]
            self.assertEqual(sum(axis not in q for q in removal), 1)
            for q in removal:
                self.assertEqual(q['mode'], ['work'])
                self.assertEqual(q['sort'], ['name'])
                self.assertEqual(q['q'], ['شرکت'])
                self.assertNotIn('page', q)
                self.assertNotIn('unexpected', q)
            self.assertEqual(parse_qs(response.context['clear_filters_query']),
                             {'mode':['work'], 'sort':['name'], 'q':['شرکت']})
            unfiltered = self.client.get(reverse('home-v210-preview'))
            self.assertContains(unfiltered, reverse('company-v210-preview', args=[self.company.pk]))
