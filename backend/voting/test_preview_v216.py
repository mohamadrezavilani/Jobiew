"""Staff-only six-axis input preview is never a live vote collection form."""
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.test import TestCase, override_settings
from django.urls import reverse

from companies.models import Company
from criteria_v2.registry import axes_for
from voting.models import ActiveVote, VoteRevision, IdentityVerification


@override_settings(DEBUG=True)
class VotePreviewV216Tests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            id='vote-preview-company-v216', source_url='https://example.test/v216-company',
            source_name='archive', display_name='شرکت تست فرم رأی ۶+۶',
        )
        User = get_user_model()
        cls.staff = User.objects.create_superuser(
            username='vote-preview-staff', email='staff-v216@example.test',
            password='unit-test-only',
        )
        cls.member = User.objects.create_user(
            username='vote-preview-member', password='unit-test-only',
        )

    def url(self):
        return reverse('vote-v216-preview', args=[self.company.pk])

    def flags(self):
        return {
            'JOBIEW_VOTE_V216_PREVIEW_ENABLED': '1',
            'JOBIEW_HOMEPAGE_PREVIEW_ENABLED': '1',
        }

    def test_closed_by_default_public_and_regular_user_cannot_access(self):
        self.client.force_login(self.staff)
        with patch.dict('os.environ', {'JOBIEW_VOTE_V216_PREVIEW_ENABLED': '0'}):
            self.assertEqual(self.client.get(self.url()).status_code, 404)
        self.client.logout()
        with patch.dict('os.environ', self.flags()):
            self.assertEqual(self.client.get(self.url()).status_code, 403)
            self.client.force_login(self.member)
            self.assertEqual(self.client.get(self.url()).status_code, 403)
            self.client.force_login(self.staff)
            self.assertEqual(self.client.get(self.url()).status_code, 200)

    def test_only_get_with_six_correct_axes_and_no_submission(self):
        self.client.force_login(self.staff)
        with patch.dict('os.environ', self.flags()):
            work = self.client.get(self.url())
            interview = self.client.get(self.url(), {'kind': 'interview'})
            post = self.client.post(self.url(), {'scores': '7'})
            head = self.client.head(self.url())
        self.assertTemplateUsed(work, 'voting/preview_v216.html')
        self.assertEqual(post.status_code, 405)
        self.assertEqual(head.status_code, 405)  # GET-only, no HEAD handlers
        for kind, response in [('work', work), ('interview', interview)]:
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, 'فقط پیش‌نمایش خصوصی رابط کاربری')
            self.assertContains(response, 'disabled aria-disabled="true"')
            self.assertContains(response, 'selected>بدون امتیاز</option>', count=6)
            self.assertEqual(response.content.decode().count('data-preview-score="'), 6)
            for axis in axes_for(kind):
                self.assertContains(response, axis.label)
            others = 'interview' if kind == 'work' else 'work'
            self.assertNotContains(response, axes_for(others)[0].key)
            self.assertIn('noindex', response['X-Robots-Tag'])
            self.assertIn('no-store', response['Cache-Control'])
            self.assertIn("frame-ancestors 'none'", response['Content-Security-Policy'])
            self.assertNotContains(response, '<form')
        self.assertEqual(VoteRevision.objects.count(), 0)
        self.assertEqual(ActiveVote.objects.count(), 0)
        self.assertEqual(IdentityVerification.objects.count(), 0)

    def test_family_choices_only_for_work_and_invalid_parameters_rejected(self):
        self.client.force_login(self.staff)
        with patch.dict('os.environ', self.flags()):
            valid = self.client.get(self.url(), {
                'kind': 'work', 'family': 'tech_product_data',
            })
            wrong_kind = self.client.get(self.url(), {
                'kind': 'interview', 'family': 'tech_product_data',
            })
            unknown = self.client.get(self.url(), {'family': 'unknown-family'})
            duplicated = self.client.get(self.url() +
                '?kind=work&kind=interview')
            duplicated_family = self.client.get(self.url() +
                '?family=tech_product_data&family=customer_support')
        self.assertEqual(valid.status_code, 200)
        self.assertContains(valid, 'فناوری، محصول و داده')
        for result in (wrong_kind, unknown, duplicated, duplicated_family):
            self.assertEqual(result.status_code, 400)
        self.assertEqual(ActiveVote.objects.count(), 0)

    def test_assets_are_local_preview_without_network_or_vote_write(self):
        for resource in ('voting/js/preview_v216.js',
                         'voting/css/preview_v216.css'):
            file = finders.find(resource)
            self.assertIsNotNone(file)
            text = Path(file).read_text(encoding='utf8')
            self.assertNotIn('data:font/woff2;base64', text)
        js = Path(finders.find('voting/js/preview_v216.js')).read_text(
            encoding='utf8')
        for forbidden in ('fetch(', 'XMLHttpRequest', 'localStorage',
                          'sessionStorage', 'navigator.sendBeacon',
                          'form.submit', 'POST'):
            self.assertNotIn(forbidden, js)
        self.assertIn("if (value === null) return", js)
