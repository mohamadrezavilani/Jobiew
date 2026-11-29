"""VPS readiness command is non-mutating and never prints source/user secrets."""
import io
import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from companies.management.commands.audit_release_readiness_v220 import (
    collect_release_readiness, REQUIRED_MIGRATIONS,
)
from companies.models import Company
from criteria_v2.models import CriteriaCompanyReleaseEvent, CriteriaAnalysis
from experiences.models import PublicExperience, ExperienceJobFamilyEvent
from experiences.job_families_v211 import job_title_digest
from voting.models import IdentityVerification, VoteRevision


@override_settings(DEBUG=True)
class ReleaseReadinessV220Tests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company1 = Company.objects.create(
            id='audit-v220-one', display_name='PRIVATE_COMPANY_ONE',
            source_name='archive', source_url='https://example.test/audit-v220-1',
        )
        cls.company2 = Company.objects.create(
            id='audit-v220-two', display_name='PRIVATE_COMPANY_TWO',
            source_name='archive', source_url='https://example.test/audit-v220-2',
        )
        cls.reviewer = get_user_model().objects.create_user(
            username='PRIVATE_AUDIT_REVIEWER', password='test-only',
        )
        cls.work = PublicExperience.objects.create(
            company=cls.company1, source_kind='work',
            source_url='https://example.test/audit-v220/work',
            title='PRIVATE_SOURCE_TITLE', body='PRIVATE_SOURCE_STORY',
            job_title='PRIVATE_JOB_TITLE', content_sha256='a'*64,
        )
        cls.interview = PublicExperience.objects.create(
            company=cls.company1, source_kind='interview',
            source_url='https://example.test/audit-v220/interview',
            title='PRIVATE_INTERVIEW_TITLE', content_sha256='b'*64,
        )
        cls.work_other = PublicExperience.objects.create(
            company=cls.company2, source_kind='work',
            source_url='https://example.test/audit-v220/work-other',
            title='PRIVATE_OTHER_TITLE', content_sha256='c'*64,
        )
        cls.rev = CriteriaCompanyReleaseEvent.objects.create(
            company=cls.company1, reviewer=cls.reviewer, decision='published',
            approved_runs={'1': 'a'*64},
            note='تصمیم آزمایشی صرفاً برای تست خروجی جمع‌بندی آمادگی انتشار.',
        )
        CriteriaCompanyReleaseEvent.objects.create(
            company=cls.company2, reviewer=cls.reviewer, decision='published',
            approved_runs={'2':'b'*64},
            note='انتشار آزمایشی برای بررسی اینکه hold بعدی اولویت داشته باشد.',
        )
        CriteriaCompanyReleaseEvent.objects.create(
            company=cls.company2, reviewer=cls.reviewer,
            decision='held', approved_runs={},
            note='تصمیم نگه‌داشتن و عدم انتشار اطلاعات این شرکت آزمایشی.',
        )
        cls.private = CriteriaAnalysis.objects.create(
            experience=cls.work, criteria_version='work6_v2',
            source_content_sha256='a'*64, model_name='private',
            prompt_version='private', run_id='PRIVATE_RUN_ID_V220',
            raw_payload={'engine':'jobiew_gpt6_private_checkpoint_v218',
                         'secret':'PRIVATE_CHECKPOINT_EVIDENCE'},
        )
        ExperienceJobFamilyEvent.objects.create(
            experience=cls.work, reviewer=cls.reviewer,
            family='tech_product_data',
            source_content_sha256=cls.work.content_sha256,
            job_title_sha256=job_title_digest(cls.work.job_title),
            reason='شواهد عنوان و متن برای انتساب انسانی در تست بررسی شده‌اند.',
        )

    def test_aggregate_audit_does_not_publish_private_source_or_person_identity(self):
        before = {
            'experiences': PublicExperience.objects.count(),
            'analyses': CriteriaAnalysis.objects.count(),
            'votes': VoteRevision.objects.count(),
            'identities': IdentityVerification.objects.count(),
            'reviews': ExperienceJobFamilyEvent.objects.count(),
            'releases': CriteriaCompanyReleaseEvent.objects.count(),
        }
        output = io.StringIO()
        with patch.dict('os.environ', {
            'JOBIEW_SIX_VOTING_WRITE_ENABLED':'0',
            'JOBIEW_IDENTITY_VOTE_PROVIDER_ENABLED':'0',
            'JOBIEW_HOMEPAGE_PREVIEW_ENABLED':'0',
            'JOBIEW_IDENTITY_PERSON_HMAC_KEY_HEX':'',
        }):
            call_command('audit_release_readiness_v220', stdout=output)
        lines = output.getvalue().splitlines()
        result = json.loads(lines[0])
        self.assertEqual(result['mode'], 'READ_ONLY')
        self.assertEqual(result['status'], 'AUDIT_COMPLETE_NOT_PUBLIC_LAUNCH_APPROVAL')
        self.assertEqual(result['data']['companies_total'], 2)
        self.assertEqual(result['data']['experience_counts'], {
            'work': 2, 'interview': 1,
        })
        self.assertEqual(result['data']['private_checkpoint_analysis_count'], 1)
        self.assertEqual(result['data']['job_family_coverage']['current_reviewed_family_count'], 1)
        self.assertEqual(result['data']['latest_release_event_summary'][
            'companies_with_latest_published_event'], 1)
        self.assertEqual(result['data']['latest_release_event_summary'][
            'companies_with_latest_hold_event'], 1)
        self.assertFalse(result['public_six_vote_endpoint_enabled'])
        self.assertFalse(result['real_identity_provider_integration_present'])
        self.assertIn('READ_ONLY_AUDIT_NO_PUBLICATION_OR_VOTE_WRITES', lines[-1])
        for forbidden in ('PRIVATE_COMPANY_', 'PRIVATE_SOURCE', 'PRIVATE_JOB_TITLE',
                          'PRIVATE_RUN_ID', 'PRIVATE_CHECKPOINT_EVIDENCE',
                          'PRIVATE_AUDIT_REVIEWER', 'test-only', 'subject_digest'):
            self.assertNotIn(forbidden, output.getvalue())
        self.assertEqual(before['experiences'], PublicExperience.objects.count())
        self.assertEqual(before['analyses'], CriteriaAnalysis.objects.count())
        self.assertEqual(before['votes'], VoteRevision.objects.count())
        self.assertEqual(before['identities'], IdentityVerification.objects.count())
        self.assertEqual(before['reviews'], ExperienceJobFamilyEvent.objects.count())
        self.assertEqual(before['releases'], CriteriaCompanyReleaseEvent.objects.count())

    def test_bounded_live_sampling_rechecks_only_latest_published_candidate(self):
        with patch(
            'companies.management.commands.audit_release_readiness_v220.company_publication_state',
            return_value={'visible_now': False},
        ) as live:
            result = collect_release_readiness(live_sample=1)
        sample = result['data']['sample_of_live_publication_proofs']
        self.assertEqual(sample, {
            'requested':1, 'examined':1, 'visible_now':0,
            'not_visible_now':1, 'exhaustive':False,
        })
        self.assertEqual(live.call_count, 1)
        self.assertEqual(live.call_args.args[0].pk, self.company1.pk)

    def test_missing_migration_skips_data_queries_and_strict_mode_fails(self):
        output = io.StringIO()
        with patch(
            'companies.management.commands.audit_release_readiness_v220.MigrationRecorder.applied_migrations',
            return_value=set(),
        ), patch(
            'companies.management.commands.audit_release_readiness_v220.Company.objects.count',
            side_effect=AssertionError('No data table reads before migration'),
        ):
            call_command('audit_release_readiness_v220', stdout=output)
            result = json.loads(output.getvalue().splitlines()[0])
            self.assertEqual(result['status'], 'REQUIRED_MIGRATIONS_PENDING')
            self.assertIsNone(result['data'])
            self.assertEqual(len(result['schema']), len(REQUIRED_MIGRATIONS))
            self.assertFalse(result['required_migrations_present'])
            with self.assertRaises(CommandError):
                call_command('audit_release_readiness_v220',
                             assert_migrations=True, stdout=io.StringIO())

    def test_rejects_oversized_sampling_and_nonproduction_db(self):
        for size in (-1, 11):
            with self.assertRaises(CommandError):
                call_command('audit_release_readiness_v220',
                             live_sample=size, stdout=io.StringIO())
        with self.assertRaises(CommandError):
            call_command('audit_release_readiness_v220',
                         assert_production_db=True, stdout=io.StringIO())

    def test_schema_success_no_hidden_migration_and_no_side_effects(self):
        result = collect_release_readiness()
        self.assertTrue(result['required_migrations_present'])
        self.assertTrue(all(result['schema'].values()))
        self.assertTrue(result['source_text_in_report'] is False)
        self.assertTrue(result['user_identifiers_in_report'] is False)
        self.assertTrue(result['secrets_in_report'] is False)
        self.assertTrue(result['automatic_publication_or_approval'] is False)
        self.assertEqual(result['data']['sample_of_live_publication_proofs']['examined'], 0)
