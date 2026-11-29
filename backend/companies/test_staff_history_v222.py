"""Private preview history: exact live release, schema, SHA and scope required."""
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from companies.models import Company
from companies.staff_history_v222 import (
    MAX_HISTORY_POINTS_PER_KIND, staff_observed_history,
)
from criteria_v2.models import CriteriaCompanyReleaseEvent, CriteriaPublicScoreSnapshot
from criteria_v2.public_snapshot_v212 import snapshot_fingerprint
from criteria_v2.registry import axes_for


@override_settings(DEBUG=True)
class StaffObservedHistoryV222Tests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            id='staff-history-v222', display_name='PRIVATE_HISTORY_COMPANY',
            source_name='test', source_url='https://example.test/history222',
        )
        cls.staff = get_user_model().objects.create_superuser(
            username='history-v222-staff', email='history222@example.test',
            password='test-only',
        )
        cls.release = CriteriaCompanyReleaseEvent.objects.create(
            company=cls.company, reviewer=cls.staff, decision='published',
            approved_runs={'1':'a'*64},
            note='ثبت ساختگی تصمیم انتشار برای تست مشاهدهٔ خصوصی snapshot.',
        )

    def payload(self, kind, score):
        return {
            'coverage_count':1,
            'axes':[{
                'key':axis.key, 'score':float(score) if i == 0 else None,
                'count':1 if i == 0 else 0,
                'sufficiency':'partial' if i == 0 else 'insufficient',
            } for i, axis in enumerate(axes_for(kind))],
        }

    def add(self, kind='work', score=7, *, family='', release=None):
        release = release or self.release
        data = self.payload(kind, score)
        return CriteriaPublicScoreSnapshot.objects.create(
            company=self.company, release_event=release, source_kind=kind,
            family=family, source='ai', data=data,
            fingerprint=snapshot_fingerprint(release.pk, kind, family, data),
        )

    def live(self, *, release=None, visible=True, work=True, interview=True):
        return {
            'visible_now':visible,
            'release':release or self.release,
            'visible':{
                'work': {'has_scores':work},
                'interview': {'has_scores':interview},
            },
        }

    def test_no_live_release_never_reads_historical_snapshot_table(self):
        self.add()
        with patch('companies.staff_history_v222.company_publication_state',
                   return_value=self.live(visible=False)), patch(
            'companies.staff_history_v222.CriteriaPublicScoreSnapshot.objects.filter',
            side_effect=AssertionError('Do not read history after revoke'),
        ):
            report = staff_observed_history(self.company)
        self.assertEqual(report['work']['points'], [])
        self.assertEqual(report['interview']['points'], [])

    def test_current_release_work_and_interview_are_independent(self):
        self.add('work', 7)
        self.add('interview', 9)
        with patch('companies.staff_history_v222.company_publication_state',
                   return_value=self.live()):
            result = staff_observed_history(self.company)
        self.assertEqual(len(result['work']['points']), 1)
        self.assertEqual(result['work']['points'][0]['average'], 7)
        self.assertEqual(len(result['interview']['points']), 1)
        self.assertEqual(result['interview']['points'][0]['average'], 9)
        self.assertEqual(result['work']['points'][0]['coverage_count'], 1)
        self.assertEqual(result['work']['points'][0]['axes'][0]['count'], 1)
        self.assertIsNone(result['work']['points'][0]['axes'][1]['score'])
        self.assertNotIn('PRIVATE_HISTORY_COMPANY', str(result))
        self.assertNotIn('reviewer', str(result))

    def test_older_release_snapshots_disappear_after_republish(self):
        self.add('work', 3)
        new_release = CriteriaCompanyReleaseEvent.objects.create(
            company=self.company, reviewer=self.staff,
            decision='published', approved_runs={'2':'b'*64},
            note='بررسی مستقل تغییر مجوز انتشار با نسخهٔ مجدد آزمون.',
        )
        with patch('companies.staff_history_v222.company_publication_state',
                   return_value=self.live(release=new_release)):
            result = staff_observed_history(self.company)
        self.assertEqual(result['work']['points'], [])
        self.add('work', 8, release=new_release)
        with patch('companies.staff_history_v222.company_publication_state',
                   return_value=self.live(release=new_release)):
            result = staff_observed_history(self.company)
        self.assertEqual([x['average'] for x in result['work']['points']], [8])

    def test_tampered_payload_or_hash_is_rejected_after_raw_db_update(self):
        point = self.add('work', 6)
        with patch('companies.staff_history_v222.company_publication_state',
                   return_value=self.live()):
            self.assertEqual(len(staff_observed_history(self.company)['work']['points']), 1)
        CriteriaPublicScoreSnapshot.objects.filter(pk=point.pk).update(
            fingerprint='0'*64)
        with patch('companies.staff_history_v222.company_publication_state',
                   return_value=self.live()):
            self.assertFalse(staff_observed_history(self.company)['work']['points'])
        CriteriaPublicScoreSnapshot.objects.filter(pk=point.pk).update(
            fingerprint=point.fingerprint, data={'body':'PRIVATE_REVOKED_BODY'})
        with patch('companies.staff_history_v222.company_publication_state',
                   return_value=self.live()):
            self.assertFalse(staff_observed_history(self.company)['work']['points'])

    def test_current_kind_unavailable_prevents_old_kind_data(self):
        self.add('work', 7)
        self.add('interview', 9)
        with patch('companies.staff_history_v222.company_publication_state',
                   return_value=self.live(work=False)):
            report = staff_observed_history(self.company)
        self.assertEqual(report['work']['points'], [])
        self.assertEqual(len(report['interview']['points']), 1)

    def test_selected_family_requires_current_live_score_for_same_family(self):
        self.add('work', 8, family='tech_product_data')
        self.add('work', 4, family='customer_support')
        with patch('companies.staff_history_v222.company_publication_state',
                   return_value=self.live()), patch(
            'companies.staff_history_v222.public_scorecard',
            return_value={'sources': {'ai': {'available': True}}},
        ):
            tech = staff_observed_history(self.company, family='tech_product_data')
        self.assertEqual([p['average'] for p in tech['work']['points']], [8])
        with patch('companies.staff_history_v222.company_publication_state',
                   return_value=self.live()), patch(
            'companies.staff_history_v222.public_scorecard',
            return_value={'sources': {'ai': {'available': False}}},
        ):
            revoked = staff_observed_history(self.company, family='tech_product_data')
        self.assertEqual(revoked['work']['points'], [])
        with self.assertRaises(ValueError):
            staff_observed_history(self.company, family='fake_family')

    def test_history_is_bounded_and_chronological(self):
        for i in range(MAX_HISTORY_POINTS_PER_KIND + 2):
            self.add('work', 1 + i % 10)
        with patch('companies.staff_history_v222.company_publication_state',
                   return_value=self.live()):
            history = staff_observed_history(self.company)['work']['points']
        self.assertEqual(len(history), MAX_HISTORY_POINTS_PER_KIND)
        self.assertEqual([x['captured_at'] for x in history],
                         sorted(x['captured_at'] for x in history))

    def test_private_profile_render_only_for_staff_and_numeric_no_source(self):
        self.add('work', 7)
        url = reverse('company-v210-preview', args=[self.company.pk])
        flags = {'JOBIEW_STAFF_LEGACY_HISTORY_V241_ENABLED':'1',
                 'JOBIEW_COMPANY_V210_PREVIEW_ENABLED':'1',
                 'JOBIEW_HOMEPAGE_PREVIEW_ENABLED':'1'}
        with patch.dict('os.environ', flags):
            self.client.logout()
            self.assertEqual(self.client.get(url).status_code, 403)
            self.client.force_login(self.staff)
            with patch('companies.staff_history_v222.company_publication_state',
                       return_value=self.live()):
                rendered = self.client.get(url)
        self.assertEqual(rendered.status_code, 200)
        self.assertContains(rendered, 'observed-history-work')
        self.assertEqual(len(rendered.context['observed_history']['work']['points']), 1)
        self.assertContains(rendered, 'مشاهدات واقعی شرایط کاری')
        self.assertContains(rendered, 'staff-history-json-v222')
        self.assertNotContains(rendered, 'PRIVATE_REVOKED_BODY')
        self.assertNotContains(rendered, 'PRIVATE_HISTORY_COMPANY_BODY')
        self.assertIn('noindex', rendered['X-Robots-Tag'])
        self.assertIn('no-store', rendered['Cache-Control'])
        self.assertNotContains(rendered, 'PRIVATE_SOURCE_STORY')
