"""All public surfaces use the same live threshold; examples stay explicitly at 6."""
from unittest.mock import patch
from django.test import TestCase, override_settings
from django.urls import reverse
from companies.models import Company
from companies.management.commands.check_public_design_v238 import preflight


@override_settings(DEBUG=True)
class SufficiencyUIV244Tests(TestCase):
    def setUp(self):
        self.company=Company.objects.create(id='threshold-v244',display_name='شرکت آزمون',
            source_name='test',source_url='https://example.test/v244')
        self.flags={'JOBIEW_PUBLIC_DESIGN_V236_ENABLED':'1',
            'JOBIEW_HOMEPAGE_PUBLIC_ENABLED':'1',
            'JOBIEW_STAGING_RELEASED_AI_PREVIEW_ENABLED':'0',
            'JOBIEW_DISCOVERY_INDEX_V229_ENABLED':'0',
            'JOBIEW_DUAL6_PUBLICATION_ENABLED':'0',
            'JOBIEW_PUBLIC_PROOF_HISTORY_V241_ENABLED':'0'}
        self.urls=[reverse('company-index'),
            reverse('company-detail',args=[self.company.pk]),
            reverse('company-compare')+'?c='+self.company.pk,
            reverse('evaluation-guide'),reverse('how-it-works')]

    def test_all_live_pages_share_configured_threshold_including_boundary_two(self):
        for threshold in (2,6,10):
            with patch.dict('os.environ',{**self.flags,'JOBIEW_MIN_SUFFICIENT_EXPERIENCES':str(threshold)}):
                for url in self.urls:
                    with self.subTest(threshold=threshold,url=url):
                        r=self.client.get(url)
                        self.assertEqual(r.status_code,200)
                        self.assertEqual(r.context['sufficiency_threshold'],threshold)
                        self.assertEqual(r.context['sufficiency_partial_max'],threshold-1)
                        self.assertContains(r,'۱ تا '+str(threshold-1))
                        self.assertContains(r,str(threshold))
                guide=self.client.get(reverse('evaluation-guide'))
                self.assertContains(guide,'آستانهٔ این تمرین ۶ است')
                self.assertContains(guide,'data-count="8"')

    def test_invalid_threshold_preflight_stops_before_schema_or_benchmark(self):
        module='companies.management.commands.check_public_design_v238'
        for invalid in ('1','1001','unknown'):
            with (patch.dict('os.environ',{'JOBIEW_MIN_SUFFICIENT_EXPERIENCES':invalid}),
                  patch(module+'.MigrationRecorder') as recorder,
                  patch(module+'.profile_discovery') as probe):
                result=preflight(scenario='directory',max_ms=1000,max_queries=100)
                self.assertFalse(result['gates']['valid_sufficiency_threshold'])
                self.assertIsNone(result['sufficiency_threshold'])
                self.assertFalse(result['configuration_ready'])
                recorder.assert_not_called()
                probe.assert_not_called()
