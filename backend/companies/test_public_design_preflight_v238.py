"""Configuration failure must stop before DB access, and reports remain safe."""
import io
from types import SimpleNamespace
from unittest.mock import patch
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings

from companies.management.commands.check_public_design_v238 import preflight, MIGRATIONS, DISABLED_FLAGS

MODULE = 'companies.management.commands.check_public_design_v238'


@override_settings(DEBUG=False, ALLOWED_HOSTS=['public.example.test'],
                   CSRF_TRUSTED_ORIGINS=['https://public.example.test'],
                   SECURE_SSL_REDIRECT=True, SESSION_COOKIE_SECURE=True,
                   CSRF_COOKIE_SECURE=True)
class PublicDesignPreflightTests(SimpleTestCase):
    def flags(self):
        return {**dict.fromkeys(DISABLED_FLAGS, '0'),
                'JOBIEW_HOMEPAGE_PUBLIC_HOST':'public.example.test',
                'JOBIEW_IDENTITY_TRUSTED_PROVIDERS':'',
                'JOBIEW_PUBLIC_DESIGN_V236_ENABLED':'0',
                'JOBIEW_HOMEPAGE_PUBLIC_ENABLED':'0'}

    def connection(self, name='jobiew'):
        return SimpleNamespace(vendor='postgresql', settings_dict={'NAME':name})

    def test_unsafe_environment_never_touches_migration_or_benchmark(self):
        for change in ({'JOBIEW_STAGING_RELEASED_AI_PREVIEW_ENABLED':'1'},
                       {'JOBIEW_DISCOVERY_INDEX_V229_ENABLED':'1'},
                       {'JOBIEW_SIX_VOTING_WRITE_ENABLED':'1'},
                       {'JOBIEW_IDENTITY_TRUSTED_PROVIDERS':'example'},
                       {'JOBIEW_HOMEPAGE_PUBLIC_HOST':'wrong.example.test'}):
            with (self.subTest(change=change), patch.dict('os.environ', {**self.flags(), **change}),
                  patch(MODULE+'.connection', self.connection()),
                  patch(MODULE+'.MigrationRecorder') as recorder,
                  patch(MODULE+'.profile_discovery') as probe):
                report = preflight(scenario='directory', max_ms=500, max_queries=100)
                self.assertFalse(report['configuration_ready'])
                self.assertIsNone(report['migrations'])
                recorder.assert_not_called()
                probe.assert_not_called()

    def test_nonproduction_and_wildcard_hosts_fail_closed(self):
        with (patch.dict('os.environ', self.flags()),
              patch(MODULE+'.connection', self.connection('jobiew_stage')),
              patch(MODULE+'.MigrationRecorder') as recorder):
            self.assertFalse(preflight()['configuration_ready'])
            recorder.assert_not_called()
        with (override_settings(ALLOWED_HOSTS=['public.example.test', '*']),
              patch.dict('os.environ', self.flags()),
              patch(MODULE+'.connection', self.connection()),
              patch(MODULE+'.MigrationRecorder') as recorder):
            self.assertFalse(preflight()['configuration_ready'])
            recorder.assert_not_called()

    def test_schema_and_explicit_budget_are_distinct_from_launch_approval(self):
        good = {'kind':'work','scenario':'directory','status':'COMPLETE',
                'elapsed_ms':200.0,'select_query_count':15,
                'matching_companies':20,'companies_on_current_page':20,
                'private_extra':'DO_NOT_PRINT'}
        with (patch.dict('os.environ', self.flags()),
              patch(MODULE+'.connection', self.connection()),
              patch(MODULE+'.MigrationRecorder') as recorder,
              patch(MODULE+'.profile_discovery', return_value=good) as probe):
            recorder.return_value.applied_migrations.return_value = set(MIGRATIONS)
            report = preflight(scenario='directory', max_ms=500, max_queries=100)
            self.assertTrue(report['configuration_and_schema_ready'])
            self.assertTrue(report['benchmark_within_budget'])
            self.assertFalse(report['public_launch_approved'])
            self.assertFalse(report['identity_voting_ready'])
            self.assertNotIn('DO_NOT_PRINT', str(report))
            probe.assert_called_once_with(kind='work', scenario='directory')
            self.assertFalse(preflight(scenario='directory', max_ms=100, max_queries=100)['benchmark_within_budget'])
            recorder.return_value.applied_migrations.return_value = set()
            probe.reset_mock()
            self.assertFalse(preflight(scenario='directory', max_ms=500, max_queries=100)['configuration_and_schema_ready'])
            probe.assert_not_called()

    def test_strict_mode_rejects_missing_budgets_and_unsafe_db(self):
        with self.assertRaises(CommandError):
            call_command('check_public_design_v238', scenario='directory')
        out = io.StringIO()
        with (patch.dict('os.environ', self.flags()),
              patch(MODULE+'.connection', self.connection('jobiew_stage'))):
            with self.assertRaises(CommandError):
                call_command('check_public_design_v238', assert_ready=True, stdout=out)
        self.assertIn('PREFLIGHT_ONLY_NOT_PUBLIC_LAUNCH_APPROVAL', out.getvalue())
        self.assertNotIn('public.example.test', out.getvalue())
        self.assertNotIn('jobiew_stage', out.getvalue())

    def test_explicit_history_opt_in_does_not_allow_voting_or_staging(self):
        flags = {**self.flags(), 'JOBIEW_PUBLIC_PROOF_HISTORY_V241_ENABLED':'1',
                 'JOBIEW_HOMEPAGE_PUBLIC_ENABLED':'1','JOBIEW_PUBLIC_DESIGN_V236_ENABLED':'1',
                 'JOBIEW_DUAL6_PUBLICATION_ENABLED':'1',
                 'JOBIEW_GPT6_APPROVED_PUBLICATION_ENABLED':'1',
                 'JOBIEW_COMPANY_RELEASE_ONLY_ENABLED':'1'}
        with (patch.dict('os.environ',flags),
              patch(MODULE+'.connection',self.connection()),
              patch(MODULE+'.MigrationRecorder') as recorder):
            recorder.return_value.applied_migrations.return_value = set(MIGRATIONS)
            self.assertFalse(preflight()['configuration_ready'])
            recorder.assert_not_called()
            self.assertTrue(preflight(allow_proof_history=True)['configuration_and_schema_ready'])
            for change in ({'JOBIEW_SIX_VOTING_WRITE_ENABLED':'1'},
                           {'JOBIEW_STAGING_RELEASED_AI_PREVIEW_ENABLED':'1'},
                           {'JOBIEW_PUBLIC_PROOF_HISTORY_V241_ENABLED':'2'},
                           {'JOBIEW_COMPANY_RELEASE_ONLY_ENABLED':'0'}):
                with self.subTest(change=change), patch.dict('os.environ',change):
                    self.assertFalse(preflight(allow_proof_history=True)['configuration_ready'])
