"""Phase-1 acceptance: supplied editorial designs are public and do not leak private records."""
from pathlib import Path
from unittest.mock import patch

from django.contrib.staticfiles import finders
from django.test import SimpleTestCase
from django.urls import reverse

from criteria_v2.registry import axes_for


class EditorialPagesV210Tests(SimpleTestCase):
    def test_routes_are_public_read_only_and_template_backed(self):
        for url_name, template in (
            ('evaluation-guide', 'companies/evaluation_guide_v210.html'),
            ('how-it-works', 'companies/how_it_works_v210.html'),
        ):
            with self.subTest(url_name=url_name):
                url = reverse(url_name)
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertTemplateUsed(response, template)
                self.assertEqual(self.client.head(url).status_code, 200)
                self.assertEqual(self.client.post(url, {}).status_code, 405)
                self.assertIn('text/html', response['Content-Type'])
                self.assertContains(response, 'راهنمای ارزیابی')
                self.assertContains(response, reverse('company-index'))
                self.assertContains(response, reverse('evaluation-guide'))
                self.assertContains(response, reverse('how-it-works'))
                self.assertContains(response, 'href="' + reverse('company-compare') + '">مقایسه شرکت‌ها</a>')
                self.assertNotContains(response, 'jobiew_homepage.html')
                self.assertNotContains(response, 'jobiew-logo.svg')
                self.assertNotContains(response, 'data:font/woff2;base64')
                self.assertNotContains(response, 'login-notice')

    def test_guide_contains_all_current_twelve_axes_and_education(self):
        response = self.client.get(reverse('evaluation-guide'))
        self.assertContains(response, 'هر معیار را دقیق بشناس')
        for kind in ('work', 'interview'):
            for axis in axes_for(kind):
                with self.subTest(axis=axis.key):
                    self.assertContains(response, axis.label)
        for label in ('اطلاعات ناقص', 'اطلاعات کافی', 'بدون داده',
                      'data-count="0"', 'data-count="3"', 'data-count="8"'):
            self.assertContains(response, label)
        self.assertContains(response, 'evaluation_guide_v210.js')
        self.assertNotContains(response, 'نواپرداز (فرضی)')

    def test_methodology_explains_separation_human_review_and_limits(self):
        response = self.client.get(reverse('how-it-works'))
        for label in ('گردآوری از وب', 'پالایش و تشخیص ارتباط',
                      'تحلیل با کمک هوش مصنوعی', 'بررسی توسط عامل انسانی',
                      'دو مسیر اطلاعات', 'میزان اطلاعات',
                      'به‌روزرسانی', 'هوش مصنوعی'):
            self.assertContains(response, label)
        self.assertContains(response, 'امتیازدهی مستقیم کاربران')
        self.assertContains(response, 'how_it_works_v210.js')

    def test_all_assets_are_local_small_text_files_no_embedded_fonts(self):
        for name in (
            'companies/css/evaluation_guide_v210.css',
            'companies/css/how_it_works_v210.css',
            'companies/js/evaluation_guide_v210.js',
            'companies/js/how_it_works_v210.js',
        ):
            with self.subTest(name=name):
                resource = finders.find(name)
                self.assertTrue(resource)
                source = Path(resource).read_text(encoding='utf8')
                self.assertLess(len(source), 30_000)
                self.assertNotIn('data:font/woff2;base64', source)
                self.assertNotIn('jobiew_company_standalone.html', source)
                self.assertNotIn('http://', source)

    def test_no_private_checkpoint_or_paid_model_calls_for_simple_get(self):
        # Public educational pages are static HTML and must not touch databases.
        # SimpleTestCase already forbids database access. Avoid replacing its
        # _DatabaseFailure wrapper: Django restores that wrapper on teardown.
        with patch('django.db.backends.utils.CursorWrapper.execute', side_effect=AssertionError('SQL used')):
            self.assertEqual(self.client.get(reverse('evaluation-guide')).status_code, 200)
            self.assertEqual(self.client.get(reverse('how-it-works')).status_code, 200)
