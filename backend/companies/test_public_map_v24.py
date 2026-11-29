"""Public map regression; only verified-company API can populate pins."""
from decimal import Decimal
from unittest.mock import patch
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse


class PublicMapV24Tests(SimpleTestCase):
    def test_map_uses_openfreemap_not_osm_tile_server(self):
        response = self.client.get(reverse('company-map'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'tiles.openfreemap.org/styles/liberty')
        self.assertContains(response, 'maplibre-gl@5.6.0')
        self.assertNotContains(response, 'tile.openstreetmap.org')
        self.assertContains(response, 'persian_digits_v22.js')

    def test_verified_api_is_only_pin_source(self):
        response = self.client.get(reverse('company-map'))
        self.assertContains(response, reverse('verified-company-locations'))
        self.assertContains(response, 'فقط مکان‌هایی نمایش داده می‌شوند')
        self.assertContains(response, 'maplibregl.Marker')


@override_settings(DEBUG=True)
class VerifiedMapFinalV245Tests(TestCase):
    def test_direct_address_edit_revokes_pin_profile_and_checklist(self):
        from django.contrib.auth import get_user_model
        from companies.models import Company
        from companies.map_visibility_v232 import company_map_status
        from locations.models import CompanyLocation, CompanyLocationReviewEvent
        staff=get_user_model().objects.create_user(username='map-v245')
        company=Company.objects.create(id='map-v245',display_name='شرکت آزمون',
            source_name='test',source_url='https://example.test/v245',
            identity_status='verified',tech_status='verified',tehran_status='verified')
        CompanyLocationReviewEvent.objects.create(company=company,reviewer=staff,
            decision='verified',address='نشانی معتبر آزمایشی در تهران',
            latitude=Decimal('35.710000'),longitude=Decimal('51.410000'),
            evidence_url='https://example.test/location',
            rationale='مدرک آزمایشی نشانی و مختصات برای بررسی نقشه')
        url=reverse('verified-company-locations')
        profile=reverse('company-detail',args=[company.pk])
        flags={'JOBIEW_PUBLIC_DESIGN_V236_ENABLED':'1','JOBIEW_HOMEPAGE_PUBLIC_ENABLED':'1',
               'JOBIEW_STAGING_RELEASED_AI_PREVIEW_ENABLED':'0','JOBIEW_DISCOVERY_INDEX_V229_ENABLED':'0',
               'JOBIEW_DUAL6_PUBLICATION_ENABLED':'0','JOBIEW_PUBLIC_PROOF_HISTORY_V241_ENABLED':'0'}
        with patch.dict('os.environ',flags):
            response=self.client.get(url)
            self.assertEqual(len(response.json()['features']),1)
            self.assertIn('no-store',response['Cache-Control'])
            self.assertEqual(self.client.post(url).status_code,405)
            self.assertContains(self.client.get(profile),'نشانی معتبر آزمایشی')
            self.assertTrue(company_map_status(company)['visible'])
            CompanyLocation.objects.filter(company=company).update(address='PRIVATE_UNREVIEWED_ADDRESS')
            self.assertEqual(self.client.get(url).json()['features'],[])
            self.assertNotContains(self.client.get(profile),'PRIVATE_UNREVIEWED_ADDRESS')
            report=company_map_status(company)
            self.assertFalse(report['visible'])
            self.assertTrue(report['consistent'])
            self.assertFalse(next(x for x in report['checks'] if x['code']=='latest_review')['ok'])
