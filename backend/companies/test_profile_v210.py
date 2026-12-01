"""Private company redesign: 6+6 separation, released data only and verified geography."""
from pathlib import Path
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.test import TestCase, override_settings
from django.urls import reverse

from companies.models import Company
from criteria_v2.models import CriteriaAnalysis
from criteria_v2.registry import axes_for
from experiences.models import PublicExperience, ExperienceJobFamilyEvent
from experiences.job_families_v211 import job_title_digest
from locations.models import CompanyLocation, CompanyLocationReviewEvent


@override_settings(DEBUG=True)
class CompanyProfileV210Tests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            id='company-v210-profile', display_name='شرکت واقعی آزمون پروفایل',
            source_name='source', source_url='https://example.test/profile-v210',
        )
        cls.staff = get_user_model().objects.create_superuser(
            username='profile-v210-admin', email='profile-v210@example.test',
            password='test-only',
        )
        for kind in ('work', 'interview'):
            exp = PublicExperience.objects.create(
                company=cls.company, source_url=f'https://example.test/profile-v210-{kind}',
                source_kind=kind, title=f'PRIVATE_V210_{kind}_TITLE',
                body=f'PRIVATE_V210_{kind}_BODY', content_sha256='a' * 64,
            )
            CriteriaAnalysis.objects.create(
                experience=exp, criteria_version=f'{kind}6_v2',
                source_content_sha256='a' * 64, model_name='private',
                prompt_version='checkpoint-private-v210',
                run_id=f'private-v210-{kind}', review_status='pilot_unverified',
                raw_payload={'secret': f'PRIVATE_V210_{kind}_SCORE'},
            )

    def url(self):
        return reverse('company-v210-preview', args=[self.company.pk])

    def flags(self):
        return {'JOBIEW_COMPANY_V210_PREVIEW_ENABLED': '1',
                'JOBIEW_HOMEPAGE_PREVIEW_ENABLED': '1'}

    def test_disabled_by_default_not_accessible_publicly(self):
        self.client.force_login(self.staff)
        with patch.dict('os.environ', {'JOBIEW_COMPANY_V210_PREVIEW_ENABLED': '0'}):
            self.assertEqual(self.client.get(self.url()).status_code, 404)
        self.client.logout()
        with patch.dict('os.environ', self.flags()):
            self.assertEqual(self.client.get(self.url()).status_code, 403)
            self.client.force_login(self.staff)
            self.assertEqual(self.client.get(self.url()).status_code, 200)

    def test_both_independent_six_axis_schemas_and_no_private_content(self):
        self.client.force_login(self.staff)
        with patch.dict('os.environ', self.flags()):
            response = self.client.get(self.url())
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'companies/profile_v210.html')
        self.assertContains(response, 'شرکت واقعی آزمون پروفایل')
        self.assertContains(response, '1 تجربهٔ کاری قابل فهرست')
        self.assertContains(response, '1 تجربهٔ مصاحبه قابل فهرست')
        self.assertEqual(len(response.context['scopes']), 2)
        for kind in ('work', 'interview'):
            for axis in axes_for(kind):
                self.assertContains(response, axis.label)
        for marker in ('PRIVATE_V210_work_TITLE', 'PRIVATE_V210_interview_TITLE',
                       'PRIVATE_V210_work_BODY', 'PRIVATE_V210_interview_BODY',
                       'PRIVATE_V210_work_SCORE', 'PRIVATE_V210_interview_SCORE',
                       'نواپرداز', 'demo_nova', 'companyScenarioMocks'):
            self.assertNotContains(response, marker)
        # The two reference-style panels must stay independent and never
        # draw polygons, trend charts or numeric zero when no score is released.
        self.assertEqual(response.content.decode().count('class="profile-panel reference-scope experience-section '), 2)
        self.assertEqual(response.content.decode().count('class="profile-axes"'), 2)
        self.assertEqual(response.content.decode().count('class="reference-trend-empty"'), 2)
        self.assertNotContains(response, 'class="reference-radar-svg"')
        self.assertNotContains(response, '<polygon points="0,0')
        self.assertContains(response, 'امتیاز مستقیم کاربران پس از احراز هویت واقعی')
        self.assertEqual(response.context['work']['average'], None)
        self.assertEqual(response.context['interview']['average'], None)
        self.assertNotContains(response, 'company-location-dialog')
        self.assertContains(response, 'هنوز مشاهدهٔ تاریخی قابل‌اتکایی')
        self.assertIn('noindex', response['X-Robots-Tag'])
        self.assertIn('no-store', response['Cache-Control'])

    def test_unverified_location_is_never_drawn_or_linked(self):
        CompanyLocation.objects.create(
            company=self.company, address='PRIVATE_V210_UNVERIFIED_LOCATION',
            latitude=Decimal('35.6892'), longitude=Decimal('51.3890'),
            evidence_url='https://example.test/unverified',
            verification_status='unverified',
        )
        self.client.force_login(self.staff)
        with patch.dict('os.environ', self.flags()):
            response = self.client.get(self.url())
        self.assertNotContains(response, 'PRIVATE_V210_UNVERIFIED_LOCATION')
        self.assertNotContains(response, 'company-location-dialog')

    def test_verified_location_has_source_backed_link(self):
        Company.objects.filter(pk=self.company.pk).update(
            identity_status='verified', tech_status='verified', tehran_status='verified'
        )
        CompanyLocationReviewEvent.objects.create(
            company=self.company, decision='verified',
            address='خیابان آزمون، تهران، محل بررسی‌شده',
            latitude=Decimal('35.6892'), longitude=Decimal('51.3890'),
            evidence_url='https://example.test/verified-address',
            rationale='مدرک مستقل مختصات موقعیت دفتر برای آزمون مشاهده شده است.',
            reviewer=self.staff,
        )
        self.client.force_login(self.staff)
        with patch.dict('os.environ', self.flags()):
            response = self.client.get(self.url())
        self.assertContains(response, 'company-location-dialog')
        self.assertContains(response, 'openstreetmap.org/?mlat=')
        self.assertContains(response, 'خیابان آزمون، تهران')

    def test_scripts_have_no_generated_scores_or_bundled_fonts(self):
        for asset in ('companies/css/profile_v210.css', 'companies/js/profile_v210.js'):
            path = finders.find(asset)
            self.assertTrue(path)
            content = Path(path).read_text(encoding='utf8')
            self.assertNotIn('data:font/woff2;base64', content)
            self.assertNotIn('companyScenarioMocks', content)
            self.assertNotIn('demo_nova', content)
        self.client.force_login(self.staff)
        with patch.dict('os.environ', self.flags()):
            response = self.client.post(self.url(), {})
        self.assertEqual(response.status_code, 405)

    def test_work_family_selector_recalculates_count_without_touching_interview(self):
        work = PublicExperience.objects.get(company=self.company, source_kind='work')
        ExperienceJobFamilyEvent.objects.create(
            experience=work, reviewer=self.staff, family='tech_product_data',
            source_content_sha256=work.content_sha256,
            job_title_sha256=job_title_digest(work.job_title),
            reason='بازبین مستندات مربوط به دسته‌بندی شغلی را بررسی کرده است.',
        )
        self.client.force_login(self.staff)
        with patch.dict('os.environ', self.flags()):
            selected = self.client.get(self.url(), {'family': 'tech_product_data'})
            different = self.client.get(self.url(), {'family': 'customer_support'})
        self.assertEqual(selected.status_code, 200)
        self.assertEqual(selected.context['work']['count'], 1)
        self.assertEqual(selected.context['interview']['count'], 1)
        self.assertEqual(selected.context['selected_family'], 'tech_product_data')
        self.assertContains(selected, 'فناوری، محصول و داده')
        self.assertEqual(different.status_code, 200)
        self.assertEqual(different.context['work']['count'], 0)
        self.assertEqual(different.context['interview']['count'], 1)
        self.assertFalse(different.context['work']['ai']['available'])

    def test_stale_family_assignment_and_malformed_family_never_enter_work_scope(self):
        work = PublicExperience.objects.get(company=self.company, source_kind='work')
        ExperienceJobFamilyEvent.objects.create(
            experience=work, reviewer=self.staff, family='tech_product_data',
            source_content_sha256=work.content_sha256,
            job_title_sha256=job_title_digest(work.job_title),
            reason='بازبین مستندات مربوط به دسته‌بندی شغلی را بررسی کرده است.',
        )
        PublicExperience.objects.filter(pk=work.pk).update(job_title='عنوان تغییر کرده')
        self.client.force_login(self.staff)
        with patch.dict('os.environ', self.flags()):
            stale = self.client.get(self.url(), {'family': 'tech_product_data'})
            invalid = self.client.get(self.url(), {'family': 'wrong-family'})
            repeated = self.client.get(self.url()+'?family=tech_product_data&family=customer_support')
        self.assertEqual(stale.context['work']['count'], 0)
        self.assertEqual(stale.context['interview']['count'], 1)
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(repeated.status_code, 400)


class ProfileRadarGeometryTests(TestCase):
    def test_partial_adjacent_edges_and_missing_axes(self):
        from companies.profile_v210 import _radar_geometry
        from companies.public_scorecard_v210 import blank_source
        for kind in ('work', 'interview'):
            axes = blank_source(kind)['axes']
            for index in (0, 1, 3, 5):
                axes[index].update(score=7, count=1, sufficiency='partial')
            vertices, edges = _radar_geometry(axes)
            self.assertEqual(len(vertices), 6)
            self.assertEqual([e['index'] for e in edges], [0, 5])
            self.assertIsNone(vertices[2]['point'])
            self.assertIsNone(vertices[4]['point'])
            self.assertEqual(vertices[0]['point']['color'], '#d99a37')

    def test_full_coverage_and_empty_geometry(self):
        from companies.profile_v210 import _radar_geometry
        from companies.public_scorecard_v210 import blank_source
        axes = blank_source('work')['axes']
        vertices, edges = _radar_geometry(axes)
        self.assertEqual(len(vertices), 6)
        self.assertFalse(edges)
        self.assertTrue(all(v['point'] is None for v in vertices))
        for a in axes:
            a.update(score=1, count=6, sufficiency='sufficient')
        vertices, edges = _radar_geometry(axes)
        self.assertEqual(len(edges), 6)
        self.assertEqual(vertices[0]['point']['y'], 74.5)
        self.assertEqual(vertices[0]['point']['color'], '#168c91')
