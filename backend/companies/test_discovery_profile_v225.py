"""Production-safe discovery performance probe, synthetic SQLite tests only."""
import io
import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection, transaction
from django.test import TestCase

from companies.discovery_v211 import InvalidDiscoveryFilter
from companies.management.commands.profile_discovery_v225 import profile_discovery
from companies.models import Company
from criteria_v2.models import CriteriaCompanyReleaseEvent
from experiences.models import PublicExperience


class DiscoveryProfileV225Tests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.reviewer = get_user_model().objects.create_superuser(
            username='v225-profiler', email='v225@example.test',
            password='synthetic-only',
        )
        cls.companies = [
            Company.objects.create(
                id=f'v225-profile-{n}',
                display_name=f'PRIVATE_V225_COMPANY_{n}',
                source_name='unit', source_url=f'https://example.test/v225/{n}',
            ) for n in range(3)
        ]
        PublicExperience.objects.create(
            company=cls.companies[0], source_kind='work',
            source_url='https://example.test/v225/private',
            title='PRIVATE_V225_TITLE', body='PRIVATE_V225_SOURCE_STORY',
            content_sha256='a'*64,
        )
        for n in range(2):
            CriteriaCompanyReleaseEvent.objects.create(
                company=cls.companies[n], reviewer=cls.reviewer,
                decision='published', approved_runs={'1': 'a'*64},
                note='تصمیم آزمایشی فقط برای آزمون خواندن فیلترها ثبت شده است.',
            )

    def test_each_scenario_is_bounded_read_only_and_private_free(self):
        before = Company.objects.count()
        for kind in ('work', 'interview'):
            for scenario in ('directory', 'score_sort', 'count_sort',
                             'min_eight', 'coverage_none'):
                with self.subTest(kind=kind, scenario=scenario):
                    report = profile_discovery(kind=kind, scenario=scenario)
                    self.assertEqual(report['mode'], 'READ_ONLY_SELECT_ONLY')
                    self.assertEqual(report['status'], 'COMPLETE')
                    self.assertGreaterEqual(report['select_query_count'], 0)
                    if scenario != 'min_eight':
                        self.assertGreater(report['select_query_count'], 0)
                    self.assertGreaterEqual(report['elapsed_ms'], 0)
                    self.assertEqual(report['database_engine'], connection.vendor)
                    self.assertTrue(report['exhaustive_load_test'] is False)
                    self.assertFalse(report['private_text_or_names_in_report'])
                    for forbidden in ('PRIVATE_V225_', 'synthetic-only',
                                      'PRIVATE_V225_SOURCE_STORY', 'sql'):
                        if forbidden == 'sql':
                            self.assertNotIn('"sql"', json.dumps(report))
                        else:
                            self.assertNotIn(forbidden, json.dumps(report))
        self.assertEqual(Company.objects.count(), before)

    def test_live_release_scan_cap_stops_and_does_not_disclose_company(self):
        with (patch.dict('os.environ', {
                'JOBIEW_DISCOVERY_MAX_LIVE_RELEASE_SCAN':'1'}),
              patch('companies.discovery_v211.release_flags_enabled', return_value=True),
              patch('companies.discovery_v211.public_scorecard') as scorecard):
            report = profile_discovery(kind='work', scenario='min_eight')
        self.assertEqual(report['status'], 'SAFETY_GUARD_STOPPED')
        self.assertIsNone(report['matching_companies'])
        scorecard.assert_not_called()
        self.assertNotIn('PRIVATE_V225_COMPANY', str(report))

    def test_write_is_blocked_even_when_scorecard_implementation_regresses(self):
        def unexpected_db_write(company, kind, *, family=None):
            Company.objects.create(
                id='v225-should-never-write',
                display_name='PRIVATE_BAD_WRITE',
                source_name='unit', source_url='https://example.test/bad',
            )
            raise AssertionError('must never reach here')

        with (patch('companies.discovery_v211.release_flags_enabled', return_value=True),
              patch('companies.discovery_v211.public_scorecard',
                    side_effect=unexpected_db_write)):
            with self.assertRaisesRegex(RuntimeError,
                                        'DISALLOWED_NON_READ_ONLY_DISCOVERY_SQL'):
                # A savepoint also clears the broken transaction that
                # Django marks after a rejected ORM INSERT in TestCase.
                with transaction.atomic():
                    profile_discovery(kind='work', scenario='min_eight')
        self.assertFalse(Company.objects.filter(pk='v225-should-never-write').exists())

    def test_unknown_scenarios_and_production_db_guard_rejected(self):
        with self.assertRaises(ValueError):
            profile_discovery(kind='private', scenario='directory')
        with self.assertRaises(ValueError):
            profile_discovery(kind='work', scenario='invalid')
        with self.assertRaises(CommandError):
            call_command('profile_discovery_v225',
                         assert_production_db=True, stdout=io.StringIO())

    def test_command_outputs_only_counts_timings_and_no_secret_text(self):
        stdout = io.StringIO()
        call_command('profile_discovery_v225', kind='work',
                     scenario='directory', stdout=stdout)
        lines = stdout.getvalue().splitlines()
        report = json.loads(lines[0])
        self.assertEqual(report['matching_companies'], 3)
        self.assertEqual(report['companies_on_current_page'], 3)
        self.assertIn('READ_ONLY_NO_PUBLICATION_OR_USER_VOTE_WRITES', lines[-1])
        self.assertNotIn('PRIVATE_V225_', stdout.getvalue())
        self.assertNotIn('sql_text', stdout.getvalue())
