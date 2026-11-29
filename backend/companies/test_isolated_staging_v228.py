"""Staging may preview only truly released AI scores, never private proposals.

Separate HTTPS host + separate PostgreSQL DB + staff authorization, with
all public-home and unverified-vote paths disabled.
"""
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from companies.homepage_preview_v219 import isolated_staging_ai_preview_allowed
from companies.models import Company
from criteria_v2.models import CriteriaAnalysis
from experiences.models import PublicExperience


@override_settings(DEBUG=False, SECURE_SSL_REDIRECT=False,
                   ALLOWED_HOSTS=['stage.example.test'])
class IsolatedStagingReleasedAIV228Tests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            id='staging-v228-company', display_name='شرکت آزمون staging',
            source_name='synthetic', source_url='https://example.test/stage-v228')
        cls.staff = get_user_model().objects.create_superuser(
            username='stage-v228-staff', email='stage228@example.test',
            password='synthetic-only')
        cls.normal = get_user_model().objects.create_user(
            username='stage-v228-user', password='synthetic-only')
        exp = PublicExperience.objects.create(
            company=cls.company, source_kind='work',
            title='STAGE_PRIVATE_STORY_TITLE', body='STAGE_PRIVATE_SOURCE_BODY',
            source_url='https://example.test/stage-v228/story',
            content_sha256='a'*64)
        CriteriaAnalysis.objects.create(
            experience=exp, criteria_version='work6_v2',
            source_content_sha256='a'*64, model_name='private',
            prompt_version='private', run_id='stage-v228-private-run',
            review_status='pilot_unverified',
            raw_payload={'secret':'STAGE_PRIVATE_AI_OUTPUT'})

    def base_flags(self):
        return {
            'JOBIEW_HOMEPAGE_PREVIEW_ENABLED':'1',
            'JOBIEW_HOME_V210_PREVIEW_ENABLED':'1',
            'JOBIEW_HOMEPAGE_STAGING_ENABLED':'1',
            'JOBIEW_HOMEPAGE_STAGING_HOST':'stage.example.test',
            'JOBIEW_HOMEPAGE_PUBLIC_HOST':'www.example.test',
            'JOBIEW_HOMEPAGE_PUBLIC_ENABLED':'0',
            'JOBIEW_DUAL6_PUBLICATION_ENABLED':'1',
            'JOBIEW_GPT6_APPROVED_PUBLICATION_ENABLED':'1',
            'JOBIEW_COMPANY_RELEASE_ONLY_ENABLED':'1',
            'JOBIEW_STAGING_RELEASED_AI_PREVIEW_ENABLED':'1',
            'JOBIEW_STAGING_DB_NAME':'jobiew_stage',
            'JOBIEW_SIX_VOTING_WRITE_ENABLED':'0',
            'JOBIEW_IDENTITY_VOTE_PROVIDER_ENABLED':'0',
        }

    def stage_connection(self, name='jobiew_stage', vendor='postgresql'):
        return SimpleNamespace(vendor=vendor, settings_dict={'NAME': name})

    def test_explicit_isolated_db_and_all_flags_required(self):
        with patch.dict('os.environ', self.base_flags()), patch(
                'companies.homepage_preview_v219.connection',
                self.stage_connection()):
            self.assertTrue(isolated_staging_ai_preview_allowed())
            for key, value in (
                ('JOBIEW_STAGING_DB_NAME', 'jobiew'),
                ('JOBIEW_STAGING_DB_NAME', ''),
                ('JOBIEW_STAGING_RELEASED_AI_PREVIEW_ENABLED', '0'),
                ('JOBIEW_HOMEPAGE_STAGING_ENABLED', '0'),
                ('JOBIEW_HOMEPAGE_PUBLIC_ENABLED', '1'),
                ('JOBIEW_GPT6_APPROVED_PUBLICATION_ENABLED', '0'),
                ('JOBIEW_COMPANY_RELEASE_ONLY_ENABLED', '0'),
                ('JOBIEW_SIX_VOTING_WRITE_ENABLED', '1'),
                ('JOBIEW_IDENTITY_VOTE_PROVIDER_ENABLED', '1'),
            ):
                with self.subTest(key=key), patch.dict('os.environ', {key: value}):
                    self.assertFalse(isolated_staging_ai_preview_allowed())
        with patch.dict('os.environ', self.base_flags()), patch(
                'companies.homepage_preview_v219.connection',
                self.stage_connection(name='jobiew')):
            self.assertFalse(isolated_staging_ai_preview_allowed())
        with patch.dict('os.environ', self.base_flags()), patch(
                'companies.homepage_preview_v219.connection',
                self.stage_connection(vendor='sqlite')):
            self.assertFalse(isolated_staging_ai_preview_allowed())

    def test_staff_can_preview_released_only_but_no_private_analysis(self):
        self.client.force_login(self.staff)
        with patch.dict('os.environ', self.base_flags()), patch(
                'companies.homepage_preview_v219.connection',
                self.stage_connection()):
            response = self.client.get(
                reverse('home-v210-preview'), secure=True,
                HTTP_HOST='stage.example.test')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'شرکت آزمون staging')
        self.assertNotContains(response, 'STAGE_PRIVATE_SOURCE_BODY')
        self.assertNotContains(response, 'STAGE_PRIVATE_STORY_TITLE')
        self.assertNotContains(response, 'STAGE_PRIVATE_AI_OUTPUT')
        self.assertIn('no-store', response['Cache-Control'])
        self.assertIn('noindex', response['X-Robots-Tag'])
        self.assertNotContains(response, 'امتیاز مستقیم کاربران فعال است')

    def test_public_or_wrong_host_https_and_regular_user_do_not_pass(self):
        with patch.dict('os.environ', self.base_flags()), patch(
                'companies.homepage_preview_v219.connection',
                self.stage_connection()):
            self.client.force_login(self.staff)
            for host, secure in (
                ('www.example.test', True),
                ('testserver', True),
                ('stage.example.test', False),
            ):
                with self.subTest(host=host, secure=secure):
                    response = self.client.get(
                        reverse('home-v210-preview'), HTTP_HOST=host,
                        secure=secure)
                    # Django rejects disallowed hosts with HTTP 400 before
                    # the application view; allowed-but-insecure staging gets 404.
                    self.assertEqual(response.status_code,
                        404 if host == 'stage.example.test' else 400)
            self.client.logout()
            self.assertEqual(self.client.get(
                reverse('home-v210-preview'), HTTP_HOST='stage.example.test',
                secure=True).status_code, 403)
            self.client.force_login(self.normal)
            self.assertEqual(self.client.get(
                reverse('home-v210-preview'), HTTP_HOST='stage.example.test',
                secure=True).status_code, 403)

    def test_staging_preview_disabled_on_production_database(self):
        self.client.force_login(self.staff)
        with patch.dict('os.environ', self.base_flags()), patch(
                'companies.homepage_preview_v219.connection',
                self.stage_connection(name='jobiew')):
            response = self.client.get(
                reverse('home-v210-preview'), HTTP_HOST='stage.example.test',
                secure=True)
        self.assertEqual(response.status_code, 404)


    def test_real_score_staging_blocks_anonymous_public_routes_and_api(self):
        flags = self.base_flags()
        urls = [
            reverse('company-index'), reverse('company-directory'),
            reverse('company-detail', args=[self.company.pk]),
            reverse('company-compare') + '?c=' + self.company.pk,
            reverse('public-company-scorecard', args=[self.company.pk]),
            reverse('verified-company-locations'),
            reverse('company-map'), reverse('evaluation-guide'), reverse('how-it-works'),
        ]
        with patch.dict('os.environ', flags), patch(
                'workplace_insights.staging_access_v235.isolated_staging_ai_preview_allowed',
                return_value=True):
            for path in urls:
                response = self.client.get(path, secure=True, HTTP_HOST='stage.example.test')
                self.assertEqual(response.status_code, 403, path)
                self.assertIn('no-store', response['Cache-Control'])
                self.assertNotContains(response, 'STAGE_PRIVATE_AI_OUTPUT', status_code=403)
            self.client.force_login(self.normal)
            self.assertEqual(self.client.get(urls[4], secure=True,
                                             HTTP_HOST='stage.example.test').status_code, 403)
            self.client.logout()
            login = self.client.get(reverse('admin:login'), secure=True,
                                    HTTP_HOST='stage.example.test')
            self.assertEqual(login.status_code, 200)
            self.client.force_login(self.staff)
            api = self.client.get(urls[4], secure=True, HTTP_HOST='stage.example.test')
            self.assertEqual(api.status_code, 200)
            self.assertIn('no-store', api['Cache-Control'])
            self.assertIn('noindex', api['X-Robots-Tag'])
            self.assertNotContains(api, 'STAGE_PRIVATE_AI_OUTPUT')

    def test_real_score_staging_misconfigured_db_blocks_even_public_paths(self):
        with patch.dict('os.environ', self.base_flags()), patch(
                'companies.homepage_preview_v219.connection',
                self.stage_connection(name='jobiew')):
            self.client.force_login(self.staff)
            response = self.client.get(reverse('public-company-scorecard', args=[self.company.pk]),
                                       secure=True, HTTP_HOST='stage.example.test')
            self.assertEqual(response.status_code, 404)
            self.assertIn('no-store', response['Cache-Control'])

    def test_staging_switch_off_leaves_public_routes_accessible(self):
        with patch.dict('os.environ', {
                **self.base_flags(), 'JOBIEW_STAGING_RELEASED_AI_PREVIEW_ENABLED': '0',
                'JOBIEW_DUAL6_PUBLICATION_ENABLED': '0'}):
            response = self.client.get(reverse('public-company-scorecard', args=[self.company.pk]),
                                       secure=True, HTTP_HOST='stage.example.test')
            self.assertEqual(response.status_code, 200)
            self.assertNotContains(response, 'STAGE_PRIVATE_AI_OUTPUT')
