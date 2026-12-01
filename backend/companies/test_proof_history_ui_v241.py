"""Proof chart UI: no legacy history on anonymous routes, default off."""
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from companies.models import Company
from criteria_v2.models import CriteriaCompanyReleaseEvent, CriteriaPublicScoreSnapshot
from criteria_v2.registry import axes_for
from criteria_v2.proof_history_v240 import capture_proof_observation


@override_settings(DEBUG=True)
class ProofHistoryUIV241Tests(TestCase):
    def setUp(self):
        self.company = Company.objects.create(id='v241-history',display_name='شرکت آزمون',
            source_name='test',source_url='https://example.test/v241')
        self.staff = get_user_model().objects.create_superuser(username='v241-staff')
        self.release = CriteriaCompanyReleaseEvent.objects.create(company=self.company,
            reviewer=self.staff,decision='published',approved_runs={'1':'a'*64},
            note='Synthetic proof history chart test, never a real release.')
        self.key = axes_for('work')[0].key
        self.flags = {'JOBIEW_PUBLIC_DESIGN_V236_ENABLED':'1',
                      'JOBIEW_HOMEPAGE_PUBLIC_ENABLED':'1',
                      'JOBIEW_DISCOVERY_INDEX_V229_ENABLED':'0',
                      'JOBIEW_STAGING_RELEASED_AI_PREVIEW_ENABLED':'0',
                      'JOBIEW_DUAL6_PUBLICATION_ENABLED':'1',
                      'JOBIEW_GPT6_APPROVED_PUBLICATION_ENABLED':'1',
                      'JOBIEW_COMPANY_RELEASE_ONLY_ENABLED':'1',
                      'JOBIEW_PUBLIC_PROOF_HISTORY_V241_ENABLED':'0',
                      'JOBIEW_STAFF_LEGACY_HISTORY_V241_ENABLED':'0',
                      'JOBIEW_HOME_V210_PREVIEW_ENABLED':'1',
                      'JOBIEW_COMPANY_V210_PREVIEW_ENABLED':'1',
                      'JOBIEW_HOMEPAGE_PREVIEW_ENABLED':'1'}
        self.url = reverse('company-detail',args=[self.company.pk])
        self.rows = [(1,self.key,7)]
        producer = patch('criteria_v2.proof_history_v240._approved_dimension_rows',
            side_effect=lambda c,k: list(self.rows) if k == 'work' else [])
        producer.start()
        self.addCleanup(producer.stop)

    def test_public_history_off_never_calls_any_history_reader(self):
        with (patch.dict('os.environ',self.flags),
              patch('companies.profile_v210.proof_chart_history',side_effect=AssertionError('history disabled')),
              patch('companies.profile_v210.staff_observed_history',side_effect=AssertionError('legacy private'))):
            r = self.client.get(self.url)
        self.assertEqual(r.status_code,200)
        self.assertNotContains(r,'proof-history-json-v241')
        self.assertNotContains(r,'staff-history-json-v222')

    def test_public_opt_in_uses_only_live_validated_numeric_points_and_revokes(self):
        with patch.dict('os.environ',{**self.flags,'JOBIEW_PUBLIC_PROOF_HISTORY_V241_ENABLED':'1'}):
            capture_proof_observation(self.company,apply=True)
            self.rows.append((2,self.key,9))
            capture_proof_observation(self.company,apply=True)
            self.rows.pop()
            self.rows.append((3,self.key,5))
            capture_proof_observation(self.company,apply=True)
            r = self.client.get(self.url)
            self.assertContains(r,'proof-history-json-v241')
            self.assertNotContains(r,'staff-history-json-v222')
            self.assertNotContains(r,'commitments')
            self.assertEqual(len(r.context['observed_history']['work']['points']),2)
            self.assertTrue(r.context['observed_history']['work']['points'][1]['break_before'])
            self.assertEqual(r.context['observed_history']['interview']['points'],[])
            self.assertContains(r,'روند امتیازهای تجربه مصاحبه')
            self.assertContains(r,'هنوز مشاهدهٔ تاریخی قابل‌اتکایی')
            self.rows.clear()
            revoked = self.client.get(self.url)
            self.assertEqual(revoked.context['observed_history']['work']['points'],[])
            self.assertNotContains(revoked,'observed-history-work')
            self.assertContains(revoked,'روند امتیازهای تجربه کاری')
            self.assertContains(revoked,'هنوز مشاهدهٔ تاریخی قابل‌اتکایی')
            self.assertIn('no-store',revoked['Cache-Control'])
        self.assertEqual(CriteriaPublicScoreSnapshot.objects.count(),3)

    def test_staff_default_uses_proof_history_not_legacy(self):
        self.client.force_login(self.staff)
        with (patch.dict('os.environ',self.flags),
              patch('companies.profile_v210.staff_observed_history',side_effect=AssertionError('legacy disabled'))):
            capture_proof_observation(self.company,apply=True)
            r = self.client.get(reverse('company-v210-preview',args=[self.company.pk]))
        self.assertContains(r,'proof-history-json-v241')
        self.assertNotContains(r,'staff-history-json-v222')


    @override_settings(DEBUG=False, ALLOWED_HOSTS=['jobiew.ir'],
                       CSRF_TRUSTED_ORIGINS=['https://jobiew.ir'], SECURE_SSL_REDIRECT=False)
    def test_staff_capture_is_explicit_csrf_protected_and_does_not_activate_history(self):
        from django.test import Client
        from django.contrib.admin.models import LogEntry
        flags={**self.flags,'JOBIEW_PRIVATE_CHECKPOINT_REVIEW_ENABLED':'1',
               'JOBIEW_CHECKPOINT_PUBLIC_HOST':'jobiew.ir',
               'JOBIEW_CHECKPOINT_STAGING_ENABLED':'0'}
        client=Client(enforce_csrf_checks=True)
        client.force_login(self.staff)
        url=reverse('admin:companies_company_history_capture',args=[self.company.pk])
        with patch.dict('os.environ',flags):
            page=client.get(url,secure=True,HTTP_HOST='jobiew.ir')
            self.assertEqual(page.status_code,200)
            self.assertTrue(page.context['can_capture'])
            self.assertFalse(page.context['public_history_on'])
            self.assertFalse(CriteriaPublicScoreSnapshot.objects.exists())
            data={'kind':'work','confirm_capture':'yes',
                  'csrfmiddlewaretoken':client.cookies['csrftoken'].value}
            denied=client.post(url,data,secure=True,HTTP_HOST='jobiew.ir',
                               HTTP_ORIGIN='https://evil.invalid')
            self.assertEqual(denied.status_code,403)
            missing=client.post(url,{**data,'confirm_capture':''},secure=True,
                                HTTP_HOST='jobiew.ir',HTTP_ORIGIN='https://jobiew.ir')
            self.assertEqual(missing.status_code,400)
            self.assertFalse(CriteriaPublicScoreSnapshot.objects.exists())
            ok=client.post(url,data,secure=True,HTTP_HOST='jobiew.ir',
                           HTTP_ORIGIN='https://jobiew.ir')
            self.assertEqual(ok.status_code,302)
            self.assertEqual(CriteriaPublicScoreSnapshot.objects.count(),1)
            self.assertEqual(LogEntry.objects.filter(user=self.staff,object_id=self.company.pk).count(),1)
            again=client.post(url,data,secure=True,HTTP_HOST='jobiew.ir',
                              HTTP_ORIGIN='https://jobiew.ir')
            self.assertEqual(again.status_code,302)
            self.assertEqual(CriteriaPublicScoreSnapshot.objects.count(),1)
            after=client.get(url,secure=True,HTTP_HOST='jobiew.ir')
            self.assertEqual(after.context['point_count'],1)
            self.assertFalse(after.context['can_capture'])
            self.assertNotContains(after,'commitments')
            self.assertFalse(after.context['public_history_on'])
            client.logout()
            self.assertEqual(client.get(url,secure=True,HTTP_HOST='jobiew.ir').status_code,302)
