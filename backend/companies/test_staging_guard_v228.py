"""Isolated staging is not production release, and preflight is read only."""
from types import SimpleNamespace
from unittest.mock import patch
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings

from companies.management.commands.check_isolated_staging_v228 import (
    staging_guard_report, REQUIRED_MIGRATIONS,
)


@override_settings(
    DEBUG=False, ALLOWED_HOSTS=['stage.example.test'],
    SECURE_SSL_REDIRECT=True, SESSION_COOKIE_SECURE=True,
    CSRF_COOKIE_SECURE=True,
)
class StagingGateV228Tests(SimpleTestCase):
    def env(self):
        return {
            'JOBIEW_HOMEPAGE_STAGING_HOST':'stage.example.test',
            'JOBIEW_HOMEPAGE_PUBLIC_HOST':'www.example.test',
            'JOBIEW_STAGING_DB_NAME':'jobiew_stage',
            'JOBIEW_HOMEPAGE_STAGING_ENABLED':'1',
            'JOBIEW_HOMEPAGE_PREVIEW_ENABLED':'1',
            'JOBIEW_STAGING_RELEASED_AI_PREVIEW_ENABLED':'1',
            'JOBIEW_DUAL6_PUBLICATION_ENABLED':'1',
            'JOBIEW_GPT6_APPROVED_PUBLICATION_ENABLED':'1',
            'JOBIEW_COMPANY_RELEASE_ONLY_ENABLED':'1',
            'JOBIEW_HOMEPAGE_PUBLIC_ENABLED':'0',
            'JOBIEW_SIX_VOTING_WRITE_ENABLED':'0',
            'JOBIEW_IDENTITY_VOTE_PROVIDER_ENABLED':'0',
        }

    def fake_db(self, name='jobiew_stage', vendor='postgresql'):
        return SimpleNamespace(vendor=vendor, settings_dict={'NAME':name})

    def test_valid_independent_config_is_ready_only_if_migrations_applied(self):
        from unittest.mock import MagicMock
        fake = self.fake_db()
        recorder = MagicMock()
        recorder.return_value.applied_migrations.return_value = set(REQUIRED_MIGRATIONS)
        with (patch.dict('os.environ', self.env()),
              patch('companies.management.commands.check_isolated_staging_v228.connection', fake),
              patch('companies.homepage_preview_v219.connection', fake),
              patch('companies.management.commands.check_isolated_staging_v228.MigrationRecorder', recorder)):
            report = staging_guard_report()
        self.assertTrue(report['ready_for_staff_preview'])
        self.assertTrue(report['configuration_ready'])
        self.assertTrue(report['separate_stage_database'])
        self.assertFalse(report['ready_for_public_cutover'])
        self.assertFalse(report['publication_or_database_writes'])
        self.assertFalse(report['verified_real_source_rights'])
        self.assertTrue(all(report['migrations'].values()))

    def test_missing_migration_is_not_ready(self):
        fake = self.fake_db()
        with (patch.dict('os.environ', self.env()),
              patch('companies.management.commands.check_isolated_staging_v228.connection', fake),
              patch('companies.homepage_preview_v219.connection', fake),
              patch('companies.management.commands.check_isolated_staging_v228.MigrationRecorder') as rec):
            rec.return_value.applied_migrations.return_value = set()
            report = staging_guard_report()
        self.assertTrue(report['configuration_ready'])
        self.assertFalse(report['ready_for_staff_preview'])
        self.assertFalse(any(report['migrations'].values()))

    def test_production_database_or_public_host_fail_before_any_schema_read(self):
        for db_name, allowed in (
            ('jobiew', ['stage.example.test']),
            ('jobiew_stage', ['stage.example.test','www.example.test']),
            ('jobiew_stage', ['.example.test']),
            ('jobiew_stage', ['*']),
        ):
            with (self.subTest(db_name=db_name, allowed=allowed),
                  override_settings(ALLOWED_HOSTS=allowed),
                  patch.dict('os.environ', self.env()),
                  patch('companies.management.commands.check_isolated_staging_v228.connection', self.fake_db(name=db_name)),
                  patch('companies.homepage_preview_v219.connection', self.fake_db(name=db_name)),
                  patch('companies.management.commands.check_isolated_staging_v228.MigrationRecorder') as rec):
                report = staging_guard_report()
            self.assertFalse(report['ready_for_staff_preview'])
            self.assertIsNone(report['migrations'])
            rec.assert_not_called()

    def test_staging_gate_requires_https_and_secure_cookies(self):
        with (override_settings(SESSION_COOKIE_SECURE=False),
              patch.dict('os.environ', self.env()),
              patch('companies.management.commands.check_isolated_staging_v228.connection', self.fake_db()),
              patch('companies.homepage_preview_v219.connection', self.fake_db()),
              patch('companies.management.commands.check_isolated_staging_v228.MigrationRecorder') as rec):
            report = staging_guard_report()
        self.assertFalse(report['configuration_ready'])
        self.assertIsNone(report['migrations'])
        rec.assert_not_called()

    def test_staging_gate_rejects_real_vote_or_unapproved_flags(self):
        for change in (
            {'JOBIEW_SIX_VOTING_WRITE_ENABLED':'1'},
            {'JOBIEW_IDENTITY_VOTE_PROVIDER_ENABLED':'1'},
            {'JOBIEW_STAGING_RELEASED_AI_PREVIEW_ENABLED':'0'},
            {'JOBIEW_HOMEPAGE_PUBLIC_ENABLED':'1'},
            {'JOBIEW_HOMEPAGE_PREVIEW_ENABLED':'0'},
        ):
            with (self.subTest(change=change),
                  patch.dict('os.environ', {**self.env(),**change}),
                  patch('companies.management.commands.check_isolated_staging_v228.connection', self.fake_db()),
                  patch('companies.homepage_preview_v219.connection', self.fake_db())):
                report = staging_guard_report()
            self.assertFalse(report['configuration_ready'])
            self.assertIsNone(report['migrations'])

    def test_assert_ready_command_refuses_unsafe_state_without_leak(self):
        import io
        out = io.StringIO()
        with (patch.dict('os.environ', self.env()),
              patch('companies.management.commands.check_isolated_staging_v228.connection',
                    self.fake_db(name='jobiew')),
              patch('companies.homepage_preview_v219.connection',
                    self.fake_db(name='jobiew'))):
            with self.assertRaises(CommandError):
                call_command('check_isolated_staging_v228',
                             assert_ready=True, stdout=out)
        text = out.getvalue()
        self.assertIn('STAGING_READ_ONLY_NO_PUBLIC_CUTOVER', text)
        self.assertNotIn('stage.example.test', text)
        self.assertNotIn('jobiew_stage', text)
        self.assertNotIn('synthetic-only', text.lower())


    def test_optional_index_audit_fails_closed_before_catalog_on_unsafe_config(self):
        with (patch.dict('os.environ', self.env()),
              patch('companies.management.commands.check_isolated_staging_v228.connection',
                    self.fake_db(name='jobiew')),
              patch('companies.homepage_preview_v219.connection',
                    self.fake_db(name='jobiew')),
              patch('companies.management.commands.check_isolated_staging_v228.index_trigger_catalog_ok') as catalog):
            report = staging_guard_report(inspect_index=True)
        catalog.assert_not_called()
        self.assertFalse(report['ready_for_index_preview'])
        self.assertIsNone(report['index_triggers_ok'])

    def test_optional_index_audit_requires_triggers_and_current_generation(self):
        for triggers, generation, expected in ((False, 7, False), (True, None, False), (True, 0, True)):
            with (self.subTest(triggers=triggers, generation=generation),
                  patch.dict('os.environ', self.env()),
                  patch('companies.management.commands.check_isolated_staging_v228.connection', self.fake_db()),
                  patch('companies.homepage_preview_v219.connection', self.fake_db()),
                  patch('companies.management.commands.check_isolated_staging_v228.MigrationRecorder') as rec,
                  patch('companies.management.commands.check_isolated_staging_v228.index_trigger_catalog_ok',
                        return_value=triggers),
                  patch('companies.discovery_index_v229.current_index_generation',
                        return_value=generation) as current):
                rec.return_value.applied_migrations.return_value = set(REQUIRED_MIGRATIONS)
                report = staging_guard_report(inspect_index=True)
            self.assertEqual(report['ready_for_index_preview'], expected)
            self.assertFalse(report['ready_for_public_cutover'])
            if not triggers:
                current.assert_not_called()
