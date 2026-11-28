"""Real-time only snapshots: immutable, safe numeric shape, no historical fabrication."""
import io
import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.core.exceptions import ValidationError
from django.test import TestCase

from companies.models import Company
from criteria_v2.models import CriteriaCompanyReleaseEvent, CriteriaPublicScoreSnapshot
from criteria_v2.registry import axes_for
from criteria_v2.public_snapshot_v212 import (
    capture_current_ai_snapshot, make_safe_payload, snapshot_fingerprint,
    snapshot_payload_is_valid,
)
from criteria_v2.sufficiency_contract_v208 import make_sufficiency
from companies.public_scorecard_v210 import approved_ai_source, blank_source


class PublicSnapshotV212Tests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            id='snapshot-v212', display_name='آزمون ثبت تغییرات واقعی',
            source_name='archive', source_url='https://example.test/v212-company',
        )
        cls.staff = get_user_model().objects.create_user(
            username='snapshot-v212-reviewer', password='test-only',
        )
        cls.release = CriteriaCompanyReleaseEvent.objects.create(
            company=cls.company, reviewer=cls.staff, decision='published',
            approved_runs={'1':'a'*64},
            note='تصمیم آزمایشی معتبر برای بررسی ثبت نقطهٔ تاریخی حقیقی.',
        )

    def state(self, *, visible=True):
        return {
            'visible_now': visible, 'release': self.release,
            'visible': {'work': {'has_scores': visible},
                        'interview': None},
        }

    def scorecard(self, company, kind, *, family=None, score=7):
        axis = axes_for(kind)[0].key
        scope = make_sufficiency(kind, 1, [(1, axis, score)])
        scope['used_experience_count'] = 1
        ai = approved_ai_source(kind, {'has_scores': True, 'scope': scope})
        return {'kind':kind, 'company_id':company.pk, 'job_family':family,
                'sources': {'ai':ai, 'users':blank_source(kind)}}

    def test_read_only_by_default_is_eligible_but_writes_nothing(self):
        with patch('criteria_v2.public_snapshot_v212.company_publication_state',
                   return_value=self.state()), patch(
            'criteria_v2.public_snapshot_v212.public_scorecard', side_effect=self.scorecard):
            result = capture_current_ai_snapshot(self.company)
        self.assertEqual(result['reason'], 'dry_run_would_insert')
        self.assertEqual(CriteriaPublicScoreSnapshot.objects.count(), 0)

    def test_real_capture_is_idempotent_within_one_release(self):
        with patch('criteria_v2.public_snapshot_v212.company_publication_state',
                   return_value=self.state()), patch(
            'criteria_v2.public_snapshot_v212.public_scorecard', side_effect=self.scorecard):
            first = capture_current_ai_snapshot(self.company, apply=True)
            second = capture_current_ai_snapshot(self.company, apply=True)
        self.assertTrue(first['created'])
        self.assertFalse(second['created'])
        self.assertEqual(second['reason'], 'already_current')
        snap = CriteriaPublicScoreSnapshot.objects.get()
        self.assertEqual(snap.source, 'ai')
        self.assertEqual(snap.release_event_id, self.release.pk)
        self.assertEqual(snap.data['axes'][0]['score'], 7.0)
        self.assertEqual(snap.data['axes'][0]['count'], 1)
        self.assertIsNone(snap.data['axes'][1]['score'])
        self.assertEqual(snap.schema_version, 'public_six_snapshot_v1')
        self.assertNotIn('body', str(snap.data))
        self.assertNotIn('evidence', str(snap.data))
        self.assertEqual(snap.fingerprint, snapshot_fingerprint(
            self.release.pk, 'work', None, snap.data))
        with self.assertRaises(ValueError):
            snap.save()
        with self.assertRaises(ValueError):
            snap.delete()

    def test_changed_observed_public_result_creates_new_real_point_not_backdate(self):
        with patch('criteria_v2.public_snapshot_v212.company_publication_state',
                   return_value=self.state()), patch(
            'criteria_v2.public_snapshot_v212.public_scorecard',
            side_effect=lambda c, k, family=None: self.scorecard(c, k, family=family, score=7)):
            first = capture_current_ai_snapshot(self.company, apply=True)
        with patch('criteria_v2.public_snapshot_v212.company_publication_state',
                   return_value=self.state()), patch(
            'criteria_v2.public_snapshot_v212.public_scorecard',
            side_effect=lambda c, k, family=None: self.scorecard(c, k, family=family, score=8)):
            second = capture_current_ai_snapshot(self.company, apply=True)
        self.assertEqual(CriteriaPublicScoreSnapshot.objects.count(), 2)
        self.assertTrue(second['created'])
        snapshots = list(CriteriaPublicScoreSnapshot.objects.order_by('captured_at'))
        self.assertNotEqual(snapshots[0].fingerprint, snapshots[1].fingerprint)
        self.assertLessEqual(snapshots[0].captured_at, snapshots[1].captured_at)

    def test_release_revocation_and_no_scores_do_not_record(self):
        with patch('criteria_v2.public_snapshot_v212.company_publication_state',
                   return_value=self.state(visible=False)), patch(
            'criteria_v2.public_snapshot_v212.public_scorecard',
            side_effect=AssertionError('no score scan without live release')):
            result = capture_current_ai_snapshot(self.company, apply=True)
        self.assertFalse(result['eligible'])
        self.assertEqual(CriteriaPublicScoreSnapshot.objects.count(), 0)

    def test_model_rejects_forged_payload_cross_company_and_invalid_hash(self):
        payload = {
            'coverage_count':1,
            'axes':[{
                'key':axis.key,
                'score':7.0 if i == 0 else None,
                'count':1 if i == 0 else 0,
                'sufficiency':'partial' if i == 0 else 'insufficient',
            } for i, axis in enumerate(axes_for('work'))]
        }
        self.assertTrue(snapshot_payload_is_valid(payload, 'work'))
        wrong = dict(payload, private_source='SECRET')
        self.assertFalse(snapshot_payload_is_valid(wrong, 'work'))
        wrong2 = dict(payload, coverage_count=0)
        self.assertFalse(snapshot_payload_is_valid(wrong2, 'work'))
        obj = CriteriaPublicScoreSnapshot(
            company=self.company, release_event=self.release,
            source_kind='work', source='ai',
            data=payload, fingerprint='0'*64,
        )
        with self.assertRaises(ValidationError):
            obj.save()
        self.assertEqual(CriteriaPublicScoreSnapshot.objects.count(), 0)

    def test_command_requires_acknowledgement_and_dry_run_does_not_write(self):
        with self.assertRaises(CommandError):
            call_command('capture_public_snapshots_v212',
                         company_id=self.company.pk, kind='work', apply=True,
                         stdout=io.StringIO())
        output = io.StringIO()
        with patch('criteria_v2.public_snapshot_v212.company_publication_state',
                   return_value=self.state()), patch(
            'criteria_v2.public_snapshot_v212.public_scorecard', side_effect=self.scorecard):
            call_command('capture_public_snapshots_v212',
                         company_id=self.company.pk, kind='work', stdout=output)
        result = json.loads(output.getvalue())
        self.assertEqual(result['mode'], 'DRY_RUN_READ_ONLY')
        self.assertFalse(result['historical_backfill'])
        self.assertFalse(result['public_history_api_enabled'])
        self.assertEqual(CriteriaPublicScoreSnapshot.objects.count(), 0)

    def test_kind_and_family_are_strict(self):
        with self.assertRaises(ValueError):
            capture_current_ai_snapshot(self.company, kind='other')
        with self.assertRaises(ValueError):
            capture_current_ai_snapshot(self.company, kind='interview',
                                        family='tech_product_data')
        with self.assertRaises(CommandError):
            call_command('capture_public_snapshots_v212', company_id=self.company.pk,
                         kind='both', family='tech_product_data')
