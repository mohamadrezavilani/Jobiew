"""Default-off candidate public design; never exposes staff history."""
from unittest.mock import patch
from django.test import TestCase, override_settings
from django.urls import reverse
from companies.models import Company
from criteria_v2.models import CriteriaAnalysis
from experiences.models import PublicExperience


@override_settings(DEBUG=True)
class PublicDesignV236Tests(TestCase):
    def setUp(self):
        self.company = Company.objects.create(id='v236-public-company', display_name='شرکت آزمون',
            source_name='test', source_url='https://example.test/v236')
        experience = PublicExperience.objects.create(company=self.company, source_kind='work',
            title='V236_PRIVATE_TITLE', body='V236_PRIVATE_BODY',
            source_url='https://example.test/v236-source', content_sha256='a'*64)
        CriteriaAnalysis.objects.create(experience=experience, criteria_version='work6_v2',
            source_content_sha256='a'*64, model_name='private', prompt_version='v236',
            run_id='v236-private', review_status='pilot_unverified',
            raw_payload={'V236_PRIVATE_SCORE': 9})
        self.flags = {'JOBIEW_PUBLIC_DESIGN_V236_ENABLED':'1',
                      'JOBIEW_HOMEPAGE_PUBLIC_ENABLED':'1',
                      'JOBIEW_STAGING_RELEASED_AI_PREVIEW_ENABLED':'0',
                      'JOBIEW_DISCOVERY_INDEX_V229_ENABLED':'0',
                      'JOBIEW_DUAL6_PUBLICATION_ENABLED':'0',
                      'JOBIEW_COMPANY_V210_PREVIEW_ENABLED':'1',
                      'JOBIEW_VOTE_V216_PREVIEW_ENABLED':'1'}
        self.approve_test_location(self.company)
        self.home = reverse('company-index')
        self.profile = reverse('company-detail', args=[self.company.pk])

    def test_switch_off_preserves_existing_templates(self):
        with patch.dict('os.environ', {**self.flags, 'JOBIEW_PUBLIC_DESIGN_V236_ENABLED':'0'}):
            self.assertTemplateUsed(self.client.get(self.home), 'companies/homepage_preview_v219.html')
            self.assertTemplateUsed(self.client.get(self.profile), 'companies/detail.html')
        with patch.dict('os.environ', {**self.flags, 'JOBIEW_HOMEPAGE_PUBLIC_ENABLED':'0'}):
            self.assertTemplateUsed(self.client.get(self.home), 'companies/index.html')

    def test_anonymous_candidate_uses_public_routes_and_never_reads_staff_history(self):
        with patch.dict('os.environ', self.flags), patch(
                'companies.profile_v210.staff_observed_history', side_effect=AssertionError('private history')):
            home = self.client.get(self.home)
            profile = self.client.get(self.profile)
            archive = self.client.get(self.profile, {'tab':'work'})
            self.assertEqual(self.client.head(self.home).status_code, 200)
            self.assertEqual(self.client.post(self.home).status_code, 405)
        self.assertTemplateUsed(home, 'companies/home_reference_v252.html')
        self.assertTemplateUsed(profile, 'companies/profile_v210.html')
        self.assertTemplateUsed(archive, 'companies/detail.html')
        self.assertContains(home, 'action="/"')
        self.assertContains(profile, 'href="' + self.profile + '"')
        self.assertContains(profile, 'data-profile-interactions="252"')
        self.assertNotContains(profile, 'class="family-form-v251"')
        self.assertNotContains(profile, '?tab=work')
        # Legacy metadata URL remains available without exposing raw source text.
        self.assertNotContains(archive, 'V236_PRIVATE_TITLE')
        self.assertNotContains(archive, 'V236_PRIVATE_BODY')
        for response in (home, profile):
            for secret in ('V236_PRIVATE_TITLE', 'V236_PRIVATE_BODY', 'V236_PRIVATE_SCORE',
                           'staff-history-json-v222', '/internal/companies/', '/internal/home-v210-preview/'):
                self.assertNotContains(response, secret)
            self.assertIn('no-store', response['Cache-Control'])
            self.assertIn('noindex', response['X-Robots-Tag'])

    def test_staging_index_or_staging_real_scores_switch_blocks_public_candidate(self):
        for key in ('JOBIEW_DISCOVERY_INDEX_V229_ENABLED', 'JOBIEW_STAGING_RELEASED_AI_PREVIEW_ENABLED'):
            with patch.dict('os.environ', {**self.flags, key:'1'}):
                self.assertTemplateUsed(self.client.get(self.home), 'companies/homepage_preview_v219.html')
                self.assertTemplateUsed(self.client.get(self.profile), 'companies/detail.html')

    def test_bad_filter_returns_safe_recovery_page(self):
        with patch.dict('os.environ', self.flags):
            r = self.client.get(self.home, {'sort':'unknown'})
        self.assertContains(r, 'بازگشت به جست‌وجو', status_code=400)
        self.assertIn('no-store', r['Cache-Control'])


    def test_public_card_axis_details_use_only_approved_aggregate(self):
        from companies.public_scorecard_v210 import blank_source
        source = blank_source('work')
        source.update(available=True, coverage_count=2, scored_axes=1)
        source['axes'][0].update(score=7.5, count=2, sufficiency='partial')
        from companies.discovery_v211 import discovery_context
        def synthetic_context(request, **kwargs):
            result = discovery_context(request, **kwargs)
            result['scorecards'] = {self.company.pk: {'sources': {'ai': source}}}
            return result
        with patch.dict('os.environ', self.flags), patch(
                'companies.home_v210.discovery_context', side_effect=synthetic_context):
            r = self.client.get(self.home)
        self.assertNotContains(r, 'card-axis-details')
        self.assertContains(r, 'radartrigger')
        self.assertContains(r, '"sufficiency": "partial"')
        self.assertContains(r, '2 امتیاز از تحلیل متن‌ها')
        self.assertNotContains(r, 'V236_PRIVATE_BODY')


    def test_profile_counts_distinct_released_contributors_and_compact_unavailable_ui(self):
        from companies.public_scorecard_v210 import blank_source
        from django.urls import reverse
        # The public DTO supplies distinct contributor count; six axis
        # counts overlap and must never be added to compute this number.
        work = blank_source('work')
        work.update(available=True, coverage_count=1, scored_axes=2)
        work['axes'][0].update(score=7.0, count=1, sufficiency='partial')
        work['axes'][1].update(score=5.0, count=1, sufficiency='partial')
        def card(company, kind, family=None):
            return {'sources': {'ai': work if kind == 'work' else blank_source(kind),
                                'users': blank_source(kind)}}
        with patch.dict('os.environ', {**self.flags,'JOBIEW_PUBLIC_PROOF_HISTORY_V241_ENABLED':'0'}), patch(
                'companies.profile_v210.public_scorecard',side_effect=card):
            response=self.client.get(self.profile)
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.context['work']['used_count'],1)
        self.assertEqual(response.context['work']['partial_axes'],2)
        self.assertEqual(response.context['interview']['used_count'],0)
        self.assertContains(response,'1 تجربهٔ مؤثر در امتیاز')
        self.assertContains(response,'2 معیار اطلاعات ناقص دارد')
        self.assertContains(response,'دسته‌بندی شغلی تجربه‌های قابل فهرست هنوز تکمیل نشده است')
        self.assertNotContains(response,'نمای قبلی ارزیابی')
        self.assertNotContains(response,'class="reference-trend-card observed-history"')
        self.assertNotContains(response,'class="unavailable"')
        self.assertNotContains(response,'V236_PRIVATE_BODY')
        self.assertContains(response,'راهنمای کامل ارزیابی')


    def test_home_compact_real_source_and_no_repeated_disabled_columns(self):
        with patch.dict('os.environ', self.flags):
            r=self.client.get(self.home)
        self.assertContains(r,'home_v248.css')
        self.assertContains(r,'رأی مستقیم کاربران هنوز در دسترس نیست',count=1)
        self.assertContains(r,'امتیاز قابل انتشار ندارد',count=1)
        self.assertNotContains(r,'احراز هویت و رأی مستقیم در دست توسعه')
        self.assertContains(r,'class="miniradar empty-radar-v251"')
        self.assertContains(r,'امتیاز کاربران')
        self.assertContains(r,'reference_v251.css')
        self.assertNotContains(r,'صفر، نمرهٔ نبود اطلاعات نیست')
        self.assertContains(r,'id="mapcount"')
        self.assertContains(r,'home-search-submit')
        self.assertContains(r,'home-reading-disclosure-v248')

    def approve_test_location(self, company):
        from locations.models import CompanyLocationReviewEvent
        from django.contrib.auth import get_user_model
        from decimal import Decimal
        company.identity_status = company.tech_status = company.tehran_status = 'verified'
        company.save(update_fields=['identity_status','tech_status','tehran_status'])
        reviewer = get_user_model().objects.filter(is_superuser=True).first()
        if reviewer is None:
            reviewer = get_user_model().objects.create_superuser(username='v252-location-reviewer', password='synthetic-only')
        CompanyLocationReviewEvent.objects.create(company=company, decision='verified',
            address='Synthetic verified test address', latitude=Decimal('35.700000'),
            longitude=Decimal('51.400000'), evidence_url='https://example.test/location',
            reviewer=reviewer, rationale='Synthetic reviewed location fixture only.')

    def test_map_eligibility_precedes_sort_and_pagination_and_revocation(self):
        from locations.models import CompanyLocationReviewEvent
        from django.contrib.auth import get_user_model
        from companies.public_scorecard_v210 import blank_source
        from criteria_v2.models import CriteriaCompanyReleaseEvent
        other = Company.objects.create(id='v252-other',display_name='شرکت مکان دوم',
            source_name='test',source_url='https://example.test/other')
        excluded = Company.objects.create(id='v252-no-map',display_name='شرکت بدون مکان',
            source_name='test',source_url='https://example.test/no-map')
        self.approve_test_location(other)
        reviewer=get_user_model().objects.filter(is_superuser=True).first()
        for company in (self.company,other,excluded):
            CriteriaCompanyReleaseEvent.objects.create(company=company,reviewer=reviewer,
                decision='published',approved_runs={'1':'a'*64},note='Synthetic release for sorted test.')
        def scores(company, kind, family=None):
            ai=blank_source(kind)
            ai.update(available=True,coverage_count=2 if company==self.company else 7,scored_axes=1)
            ai['axes'][0].update(score=9 if company==self.company else 5,count=2,sufficiency='partial')
            return {'sources':{'ai':ai}}
        with (patch.dict('os.environ',self.flags),patch('companies.discovery_v211.release_flags_enabled',return_value=True),
              patch('companies.discovery_v211.public_scorecard',side_effect=scores) as called):
            for sort,expected in [('ai_count',[other.pk,self.company.pk]),('ai_score',[self.company.pk,other.pk])]:
                r=self.client.get(self.home,{'sort':sort})
                self.assertEqual(r.status_code,200)
                self.assertEqual([x['company'].pk for x in r.context['cards']],expected)
                self.assertEqual(r.context['company_count'],2)
                self.assertNotContains(r,excluded.display_name)
            self.assertTrue(all(call.args[0].pk != excluded.pk for call in called.call_args_list))
            CompanyLocationReviewEvent.objects.create(company=other,decision='unverified',
                reviewer=reviewer,rationale='Synthetic location revocation for test.')
            r=self.client.get(self.home)
            self.assertEqual(r.context['company_count'],1)
            self.assertNotContains(r,other.display_name)
