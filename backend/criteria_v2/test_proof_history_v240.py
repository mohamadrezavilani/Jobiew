"""V2 proof history: synthetic producer fixture; no source rights bypass in runtime."""
import io
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from companies.models import Company
from criteria_v2.models import CriteriaCompanyReleaseEvent, CriteriaPublicScoreSnapshot
from criteria_v2.registry import axes_for
from criteria_v2.public_snapshot_v212 import snapshot_fingerprint
from criteria_v2.proof_history_v240 import (SCHEMA_V2, capture_proof_observation,
    validated_observations, proof_fingerprint)

MODULE = 'criteria_v2.proof_history_v240'

class ProofHistoryV240Tests(TestCase):
    def setUp(self):
        self.company = Company.objects.create(id='history-v240', display_name='synthetic',
            source_name='test', source_url='https://example.test/history-v240')
        self.staff = get_user_model().objects.create_user(username='history-v240')
        self.release = CriteriaCompanyReleaseEvent.objects.create(company=self.company,
            reviewer=self.staff, decision='published', approved_runs={'1':'a'*64},
            note='Synthetic release for bounded history regression tests only.')
        self.key = axes_for('work')[0].key
        self.rows = [(1,self.key,7), (2,self.key,9)]
        self.flags = patch(MODULE+'.release_flags_enabled', return_value=True)
        self.producer = patch(MODULE+'._approved_dimension_rows', side_effect=lambda c,k: list(self.rows))
        self.flags.start()
        self.producer.start()
        self.addCleanup(self.flags.stop)
        self.addCleanup(self.producer.stop)

    def test_capture_is_read_only_default_and_idempotent(self):
        self.assertTrue(capture_proof_observation(self.company)['eligible'])
        self.assertEqual(CriteriaPublicScoreSnapshot.objects.count(),0)
        self.assertTrue(capture_proof_observation(self.company,apply=True)['created'])
        self.assertFalse(capture_proof_observation(self.company,apply=True)['created'])
        row=CriteriaPublicScoreSnapshot.objects.get()
        self.assertEqual(row.schema_version,SCHEMA_V2)
        self.assertEqual(len(row.data['commitments']),2)
        points=validated_observations(self.company)
        self.assertEqual(points[0]['axes'][0]['score'],8)
        self.assertNotIn('commitments',str(points))

    def test_each_point_requires_all_original_contributors_still_eligible(self):
        capture_proof_observation(self.company,apply=True)
        self.rows.append((3,self.key,5))
        capture_proof_observation(self.company,apply=True)
        self.assertEqual(len(validated_observations(self.company)),2)
        self.rows.pop()
        self.assertEqual(len(validated_observations(self.company)),1)
        self.rows[0]=(1,self.key,8)
        self.assertEqual(validated_observations(self.company),[])

    def test_v1_never_promoted_and_tampered_aggregate_is_rejected_even_with_new_hash(self):
        capture_proof_observation(self.company,apply=True)
        row=CriteriaPublicScoreSnapshot.objects.get()
        aggregate=row.data['aggregate']
        CriteriaPublicScoreSnapshot.objects.create(company=self.company,release_event=self.release,
            source_kind='work',data=aggregate,
            fingerprint=snapshot_fingerprint(self.release.pk,'work',None,aggregate))
        self.assertEqual(len(validated_observations(self.company)),1)
        row.data['aggregate']['axes'][0]['score']=10
        CriteriaPublicScoreSnapshot.objects.filter(pk=row.pk).update(data=row.data,
            fingerprint=proof_fingerprint(self.release.pk,'work',None,row.data))
        self.assertEqual(validated_observations(self.company),[])

    def test_new_release_or_hold_hides_prior_points(self):
        capture_proof_observation(self.company,apply=True)
        CriteriaCompanyReleaseEvent.objects.create(company=self.company,reviewer=self.staff,
            decision='held',approved_runs={},note='Synthetic hold for historical visibility regression.')
        self.assertEqual(validated_observations(self.company),[])
        CriteriaCompanyReleaseEvent.objects.create(company=self.company,reviewer=self.staff,
            decision='published',approved_runs={'1':'a'*64},note='Synthetic fresh release, never inherit prior history.')
        self.assertEqual(validated_observations(self.company),[])

    def test_family_membership_is_rechecked(self):
        with patch(MODULE+'.current_family_experience_ids',return_value={1,2}):
            capture_proof_observation(self.company,family='tech_product_data',apply=True)
            self.assertEqual(len(validated_observations(self.company,family='tech_product_data')),1)
        with patch(MODULE+'.current_family_experience_ids',return_value={2}):
            self.assertEqual(validated_observations(self.company,family='tech_product_data'),[])
        self.assertEqual(validated_observations(self.company),[])

    def test_command_no_commitments_and_explicit_apply_acknowledgement(self):
        out=io.StringIO()
        call_command('capture_proof_history_v240',company_id=self.company.pk,stdout=out)
        self.assertIn('"validated_points": 0',out.getvalue())
        self.assertEqual(CriteriaPublicScoreSnapshot.objects.count(),0)
        with self.assertRaises(CommandError):
            call_command('capture_proof_history_v240',company_id=self.company.pk,apply=True,stdout=out)
