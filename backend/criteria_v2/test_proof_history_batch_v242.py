"""Bounded v2 capture orchestration, synthetic fixtures only."""
import io
import json
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from companies.models import Company
from criteria_v2.models import CriteriaCompanyReleaseEvent, CriteriaPublicScoreSnapshot
from experiences.job_families_v211 import JOB_FAMILIES

MODULE = 'criteria_v2.management.commands.capture_proof_history_batch_v242'


class ProofHistoryBatchV242Tests(TestCase):
    @classmethod
    def setUpTestData(cls):
        staff = get_user_model().objects.create_user(username='v242-reviewer')
        cls.companies = []
        for i in range(3):
            company = Company.objects.create(id=f'v242-{i}', display_name=f'PRIVATE_NAME_{i}',
                source_name='test',source_url=f'https://example.test/v242/{i}')
            cls.companies.append(company)
            CriteriaCompanyReleaseEvent.objects.create(company=company, reviewer=staff,
                decision='published',approved_runs={'1':'a'*64},
                note='Synthetic proof batch selection and bounded capture test.')
        CriteriaCompanyReleaseEvent.objects.create(company=cls.companies[2], reviewer=staff,
            decision='held',approved_runs={},note='Synthetic hold excludes latest-held company.')

    def run_batch(self, **opts):
        output=io.StringIO()
        call_command('capture_proof_history_batch_v242',stdout=output,**opts)
        return json.loads(output.getvalue())

    def test_bounded_cursor_all_families_and_separate_interview(self):
        with patch(MODULE+'.capture_proof_observation',
                   return_value={'reason':'dry_run_would_insert','created':False}) as service:
            report=self.run_batch(limit=1,include_work_families=True)
            self.assertEqual(report['scope_checks'],len(JOB_FAMILIES)+2)
            self.assertEqual(report['would_insert'],len(JOB_FAMILIES)+2)
            self.assertTrue(report['has_more_candidates'])
            self.assertEqual(report['next_after_id'],self.companies[0].pk)
            self.assertEqual([c.kwargs['family'] for c in service.call_args_list
                              if c.kwargs['kind']=='interview'],[None])
            self.assertTrue(all(not c.kwargs['apply'] for c in service.call_args_list))
            service.reset_mock()
            second=self.run_batch(after_id=report['next_after_id'],limit=1,kind='work')
            self.assertFalse(second['has_more_candidates'])
            self.assertEqual(service.call_args.args[0].pk,self.companies[1].pk)
        self.assertEqual(CriteriaPublicScoreSnapshot.objects.count(),0)
        self.assertNotIn('PRIVATE_NAME',str(report))

    def test_apply_requires_acknowledgement_switch_and_release_gates(self):
        with patch(MODULE+'.capture_proof_observation') as service:
            with self.assertRaises(CommandError):
                self.run_batch(apply=True)
            with patch.dict('os.environ',{'JOBIEW_PROOF_HISTORY_BATCH_V242_ENABLED':'0'}):
                with self.assertRaises(CommandError):
                    self.run_batch(apply=True,acknowledge_real_capture=True)
            with (patch.dict('os.environ',{'JOBIEW_PROOF_HISTORY_BATCH_V242_ENABLED':'1'}),
                  patch(MODULE+'.release_flags_enabled',return_value=False)):
                with self.assertRaises(CommandError):
                    self.run_batch(apply=True,acknowledge_real_capture=True)
            service.assert_not_called()

    def test_opt_in_never_invokes_legacy_capture(self):
        with (patch.dict('os.environ',{'JOBIEW_PROOF_HISTORY_BATCH_V242_ENABLED':'1'}),
              patch(MODULE+'.release_flags_enabled',return_value=True),
              patch(MODULE+'.capture_proof_observation',
                    return_value={'reason':'captured_now','created':True}) as service):
            report=self.run_batch(apply=True,acknowledge_real_capture=True,
                                  kind='work',family='tech_product_data',limit=2)
        self.assertEqual(report['inserted'],2)
        self.assertTrue(all(c.kwargs['apply'] and c.kwargs['family']=='tech_product_data'
                            for c in service.call_args_list))

    def test_invalid_selection_and_family_rejected(self):
        for opts in ({'limit':0},{'limit':4},{'after_id':'bad\ntext'},
                     {'kind':'interview','include_work_families':True},
                     {'kind':'both','family':'tech_product_data'},
                     {'kind':'work','family':'unknown'},
                     {'kind':'work','family':'tech_product_data','include_work_families':True}):
            with self.subTest(opts=opts), self.assertRaises(CommandError):
                self.run_batch(**opts)

    def test_real_service_rejects_unproven_source_without_writing(self):
        with patch.dict('os.environ',{'JOBIEW_DUAL6_PUBLICATION_ENABLED':'0'}):
            result=self.run_batch(limit=2,kind='work')
        self.assertEqual(result['inserted'],0)
        self.assertEqual(result['reasons'],{'no_current_proof':2})
        self.assertEqual(CriteriaPublicScoreSnapshot.objects.count(),0)
