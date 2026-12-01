"""Actual Chromium acceptance checks of the four Jobiew v2.1 page surfaces.

All data and login sessions are created inside Django's disposable test DB.
Never point this suite at jobiew.ir or production PostgreSQL.
Run only with CI's explicit synthetic browser smoke gate.
"""
import os
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import override_settings
from django.urls import reverse

from companies.models import Company
from criteria_v2.registry import axes_for
from experiences.models import PublicExperience


@override_settings(DEBUG=True)
class RealBrowserSmokeV224Tests(StaticLiveServerTestCase):
    @classmethod
    def setUpClass(cls):
        if (os.environ.get('JOBIEW_BROWSER_SYNTHETIC_CI', '0') != '1'
                or os.environ.get('WI_DB_ENGINE') != 'sqlite'):
            raise RuntimeError('Browser smoke requires explicit synthetic SQLite CI only')
        super().setUpClass()

    def setUp(self):
        self.staff = get_user_model().objects.create_superuser(
            username='browser-v224-staff', email='v224@example.test',
            password='synthetic-test-only',
        )
        self.company = Company.objects.create(
            id='browser-preview-v224',
            display_name='شرکت آزمایشی مرورگر',
            source_name='synthetic',
            source_url='https://example.test/browser-v224-company',
        )
        for kind in ('work', 'interview'):
            PublicExperience.objects.create(
                company=self.company, source_kind=kind,
                title='BROWSER_PRIVATE_SOURCE_TITLE',
                body='BROWSER_PRIVATE_SOURCE_BODY',
                source_url='https://example.test/browser-v224-'+kind,
                content_sha256=('a' if kind == 'work' else 'b') * 64,
            )
        self.client.force_login(self.staff)
        self.session_cookie = self.client.cookies[settings.SESSION_COOKIE_NAME].value
        self.flags = {
            'JOBIEW_HOMEPAGE_PREVIEW_ENABLED': '1',
            'JOBIEW_HOME_V210_PREVIEW_ENABLED': '1',
            'JOBIEW_COMPANY_V210_PREVIEW_ENABLED': '1',
            'JOBIEW_VOTE_V216_PREVIEW_ENABLED': '1',
            'JOBIEW_SIX_VOTING_WRITE_ENABLED': '0',
            'JOBIEW_IDENTITY_VOTE_PROVIDER_ENABLED': '0',
            'JOBIEW_IDENTITY_TRUSTED_PROVIDERS': '',
            'JOBIEW_DUAL6_PUBLICATION_ENABLED': '0',
            'JOBIEW_GPT6_APPROVED_PUBLICATION_ENABLED': '0',
        }

    @contextmanager
    def browser_page(self, width, height):
        # Lazy import: production and all ordinary Django/CI test runs do
        # not depend on Playwright or bundled browser executables.
        from playwright.sync_api import sync_playwright
        with sync_playwright() as driver:
            browser = driver.chromium.launch(headless=True, args=['--no-sandbox'])
            context = browser.new_context(
                viewport={'width': width, 'height': height},
                locale='fa-IR', color_scheme='light',
            )
            context.add_cookies([{
                'name': settings.SESSION_COOKIE_NAME,
                'value': self.session_cookie,
                'url': self.live_server_url,
            }])
            # No call to external map/CDN providers from CI synthetic views.
            context.route('https://**/*', lambda route: route.abort())
            page = context.new_page()
            try:
                yield page
            finally:
                context.close()
                browser.close()

    def open_page(self, page, path, *, screenshot_name):
        response = page.goto(self.live_server_url + path, wait_until='load')
        self.assertIsNotNone(response)
        self.assertEqual(response.status, 200, path)
        page.wait_for_load_state('domcontentloaded')
        body = page.locator('body').inner_text()
        self.assertNotIn('BROWSER_PRIVATE_SOURCE_BODY', body)
        self.assertNotIn('BROWSER_PRIVATE_SOURCE_TITLE', body)
        directory = Path(os.environ.get(
            'JOBIEW_BROWSER_SCREENSHOT_DIR', '/tmp/jobiew-v224-browser-ci'))
        directory.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(directory / (screenshot_name + '.png')),
                        full_page=True, animations='disabled')
        return body

    def test_real_chromium_desktop_navigation_filters_and_vote_preview(self):
        from unittest.mock import patch
        with patch.dict(os.environ, self.flags):
            with self.browser_page(1280, 850) as page:
                failures = []
                page.on('pageerror', lambda err: failures.append(str(err)))
                self.open_page(page, reverse('home-v210-preview'),
                               screenshot_name='home-desktop')
                self.assertEqual(page.locator('#list article.company').count(), 1)
                page.locator('#open').click()
                self.assertEqual(page.locator('#drawer').get_attribute('aria-modal'), 'true')
                self.assertEqual(page.locator('#open').get_attribute('aria-expanded'), 'true')
                selectors = page.locator('#filter-form select[data-axis-index]')
                self.assertEqual(selectors.count(), 6)
                selectors.first.select_option('8')
                self.assertEqual(page.locator('#filter-six-shapes circle').count(), 1)
                page.keyboard.press('Escape')
                self.assertEqual(page.locator('#open').get_attribute('aria-expanded'), 'false')
                page.locator('#open').click()
                page.locator('#filter-form button.apply').click()
                self.assertIn('min_', page.url)
                self.assertEqual(page.locator('#list article.company').count(), 0)
                self.assertIn('شرکتی با این جست', page.locator('#list').inner_text())
                page.locator('.active-filter-chip').click()
                self.assertEqual(page.locator('#list article.company').count(), 1)
                self.assertNotIn('min_', page.url)
                self.assertEqual(page.locator('.company-map-select:visible').count(), 0)

                profile = reverse('company-v210-preview', args=[self.company.pk])
                self.assertTrue(page.locator('.company-name-link').get_attribute('href').startswith(profile))
                self.open_page(page, profile, screenshot_name='profile-desktop')
                self.assertEqual(page.locator('.profile-axes li').count(), 12)
                disclosure = page.locator('.profile-axis-detail summary').first
                disclosure.focus()
                page.keyboard.press('Enter')
                self.assertTrue(page.locator('.profile-axis-detail').first.evaluate('(el) => el.open'))
                self.assertIn('اطلاعاتی برای ارزیابی این بُعد وجود ندارد', page.locator('.profile-axis-detail').first.inner_text())
                page.keyboard.press('Enter')
                self.assertEqual(page.locator('.reference-scope').count(), 2)
                self.assertEqual(page.locator('.reference-scope-panels').count(), 2)
                self.assertEqual(page.locator('.reference-radar-svg').count(), 0)
                self.assertEqual(page.locator('.reference-trend-empty').count(), 2)
                self.assertEqual(page.locator('#profile-job-family').count(), 1)
                page.locator('#profile-job-family').focus()
                self.assertNotEqual(
                    page.locator('#profile-job-family').evaluate(
                        '(element) => getComputedStyle(element).outlineStyle'),
                    'none', 'Keyboard focus must remain visible in the profile')
                page.locator('#profile-job-family').select_option('tech_product_data')
                page.locator('.profile-job-family button[type="submit"]').click()
                self.assertIn('family=tech_product_data', page.url)
                self.assertEqual(page.locator('.profile-axes li').count(), 12)

                vote = reverse('vote-v216-preview', args=[self.company.pk])
                self.open_page(page, vote, screenshot_name='vote-desktop')
                self.assertEqual(page.locator('[data-preview-score]').count(), 6)
                self.assertTrue(page.locator('.action-row button[disabled]').is_disabled())
                self.assertEqual(page.locator('#vote-chart-values circle').count(), 0)
                page.locator('[data-preview-score]').first.select_option('8')
                self.assertEqual(page.locator('#vote-chart-values circle').count(), 1)
                self.assertRegex(page.locator('#preview-count').inner_text(), '[۱1]')
                self.assertIn('رأی واقعی دریافت یا ذخیره نمی‌کند',
                              page.locator('body').inner_text())

                compare = reverse('company-compare') + '?c=' + quote(self.company.pk)
                self.open_page(page, compare, screenshot_name='compare-desktop')
                self.assertEqual(page.locator('.matrix-wrap tbody tr').count(), 6)
                page.locator('#comparison-family-select').select_option('tech_product_data')
                page.locator('.comparison-family button').click()
                self.assertIn('family=tech_product_data', page.url)
                self.assertIn('فناوری، محصول و داده', page.locator('.comparison-scope').inner_text())
                page.locator('.kind a').last.click()
                self.assertIn('kind=interview', page.url)
                self.assertNotIn('family=', page.url)
                self.assertEqual(page.locator('.matrix-wrap tbody tr').count(), 6)
                self.assertEqual(failures, [], '\n'.join(failures))

    def test_mobile_real_chromium_no_horizontal_document_overflow(self):
        from unittest.mock import patch
        with patch.dict(os.environ, self.flags):
            with self.browser_page(390, 844) as page:
                destinations = [
                    ('home', reverse('home-v210-preview')),
                    ('profile', reverse('company-v210-preview',
                                        args=[self.company.pk])),
                    ('vote', reverse('vote-v216-preview',
                                     args=[self.company.pk])),
                    ('compare', reverse('company-compare') + '?c=' +
                     quote(self.company.pk)),
                ]
                for name, path in destinations:
                    with self.subTest(name=name):
                        self.open_page(page, path, screenshot_name=name+'-mobile')
                        overflow = page.evaluate('''() => ({
                            total: document.documentElement.scrollWidth,
                            viewport: window.innerWidth,
                        })''')
                        self.assertLessEqual(
                            overflow['total'], overflow['viewport'] + 3,
                            f'{name}: {overflow}',
                        )
                self.assertEqual(page.locator('meta[name="viewport"]').count(), 1)

    def test_mobile_synthetic_history_table_scrolls_locally_without_body_overflow(self):
        """Exercise the chart+min-width table when a released numeric point exists.

        The real data gate is independently unit-tested; only this disposable
        browser run substitutes a numeric fixture, never a production view.
        """
        from datetime import datetime, timezone as utc_timezone
        from unittest.mock import patch
        fake = {
            'work': {
                'axis_labels': [a.label for a in axes_for('work')],
                'points': [{
                    'captured_at': datetime(2026, 11, 29, 6, tzinfo=utc_timezone.utc),
                    'average': 7.5,
                    'coverage_count': 2,
                    'axes': [{
                        'label': a.label,
                        'score': 7.5 if i == 0 else None,
                        'count': 2 if i == 0 else 0,
                        'sufficiency': 'partial' if i == 0 else 'insufficient',
                    } for i, a in enumerate(axes_for('work'))],
                }],
            },
            'interview': {
                'axis_labels': [a.label for a in axes_for('interview')],
                'points': [],
            },
        }
        with (patch.dict(os.environ, self.flags),
              patch('companies.profile_v210.proof_chart_history', return_value=fake)):
            with self.browser_page(390, 844) as page:
                self.open_page(
                    page, reverse('company-v210-preview', args=[self.company.pk]),
                    screenshot_name='profile-history-synthetic-mobile')
                self.assertEqual(page.locator(
                    '.observed-history-table tbody tr').count(), 1)
                self.assertEqual(page.locator('.reference-scope').count(), 2)
                self.assertEqual(page.locator(
                    '.reference-trend-card .observed-history-chart').count(), 1)
                page.locator('#observed-history-work circle').first.wait_for()
                self.assertGreaterEqual(page.locator(
                    '#observed-history-work circle').count(), 1)
                self.assertEqual(page.locator('#history-controls-work input').count(), 6)
                self.assertEqual(page.locator('#observed-history-work circle[data-history-axis="0"]').count(), 1)
                self.assertEqual(page.locator('#observed-history-work circle[data-history-axis="1"]').count(), 0)
                page.locator('#observed-history-work circle').first.focus()
                self.assertIn('اطلاعات ناقص', page.locator('#history-detail-work').inner_text())
                page.locator('#history-controls-work input').first.uncheck()
                self.assertEqual(page.locator('#observed-history-work circle').count(), 0)
                page.locator('#history-controls-work input').first.check()
                self.assertEqual(page.locator('#observed-history-work circle').count(), 1)
                page.locator('.history-table-details-v251 > summary').click()
                page.locator('.observed-history-table summary').click()
                self.assertEqual(page.locator('.history-axis-table li').count(), 6)
                self.assertLessEqual(
                    page.evaluate('document.documentElement.scrollWidth'), 393)


    def test_educational_pages_mobile_and_practice(self):
        with self.browser_page(390, 844) as page:
            failures = []
            page.on('pageerror', lambda err: failures.append(str(err)))
            self.open_page(page, reverse('evaluation-guide'), screenshot_name='guide-mobile')
            for count, phrase in ((0, 'بدون داده'), (3, 'اطلاعات ناقص'), (8, 'اطلاعات کافی')):
                selector = f'[data-count="{count}"]'
                page.locator(selector).click()
                self.assertEqual(page.locator(selector).get_attribute('aria-pressed'), 'true')
                self.assertIn(phrase, page.locator('#practice-result').inner_text())
                self.assertEqual(page.locator('[data-count][aria-pressed="true"]').count(), 1)
            self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'), 393)
            self.open_page(page, reverse('how-it-works'), screenshot_name='method-mobile')
            self.assertEqual(page.locator('#analysis').count(), 1)
            self.assertEqual(page.locator('#coverage').count(), 1)
            self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'), 393)
            self.assertEqual(failures, [], '\n'.join(failures))


    def test_verified_map_card_selection_with_stubbed_map_renderer(self):
        """Exercise our browser interaction, not the external tile service."""
        from unittest.mock import patch
        # These disposable route fixtures never enter the real location API.
        stub = """
        window.maplibregl = {
          supported: () => true,
          Map: class {
            constructor() { this.container = document.getElementById('home-map'); }
            addControl() {}
            setCenter(coords) { this.container.dataset.center = coords.join(','); }
            fitBounds() {}
            on() {}
          },
          NavigationControl: class {},
          LngLatBounds: class { extend() {} },
          Popup: class {
            setDOMContent() { return this; }
            isOpen() { return !!this.open; }
          },
          Marker: class {
            constructor() { this.element = document.createElement('button'); }
            setLngLat(coords) { this.coords = coords; return this; }
            setPopup(popup) { this.popup = popup; return this; }
            addTo(map) { map.container.appendChild(this.element); return this; }
            getElement() { return this.element; }
            getLngLat() { return this.coords; }
            getPopup() { return this.popup; }
            togglePopup() { this.popup.open = !this.popup.open; return this; }
          }
        };
        """
        with patch.dict(os.environ, self.flags):
            with self.browser_page(1280, 850) as page:
                page.route('https://unpkg.com/maplibre-gl@5.6.0/dist/maplibre-gl.js',
                           lambda route: route.fulfill(content_type='application/javascript',
                                                       body=stub))
                page.route('https://unpkg.com/maplibre-gl@5.6.0/dist/maplibre-gl.css',
                           lambda route: route.fulfill(content_type='text/css',
                                                       body='#home-map button{width:32px;height:32px}'))
                location_url = self.live_server_url + reverse('verified-company-locations')
                def locations(route):
                    route.fulfill(json={'type': 'FeatureCollection', 'features': [
                        {'type': 'Feature', 'geometry': {'type': 'Point',
                         'coordinates': [51.4, 35.7]}, 'properties': {
                            'company_id': self.company.pk, 'name': self.company.display_name}},
                        {'type': 'Feature', 'geometry': {'type': 'Point',
                         'coordinates': [51.3, 35.6]}, 'properties': {
                            'company_id': 'not-in-results', 'name': 'Excluded'}},
                    ]})
                page.route(location_url, locations)
                page.goto(self.live_server_url + reverse('home-v210-preview'))
                card = page.locator('#list article.company')
                pin = page.locator('#home-map [role="button"]')
                action = card.locator('.company-map-select')
                action.wait_for(state='visible')
                self.assertEqual(pin.count(), 1)
                self.assertRegex(page.locator('#mapcount').inner_text(), '[۱1] مکان تأییدشده در این صفحه')
                action.click()
                self.assertEqual(pin.get_attribute('aria-pressed'), 'true')
                self.assertEqual(action.get_attribute('aria-pressed'), 'true')
                self.assertIn('selected', card.get_attribute('class'))
                self.assertEqual(page.locator('#home-map').get_attribute('data-center'), '51.4,35.7')
                pin.focus()
                page.keyboard.press('Enter')
                self.assertEqual(action.get_attribute('aria-pressed'), 'true')


    def test_anonymous_public_design_candidate_desktop_and_mobile(self):
        from unittest.mock import patch
        from experiences.models import ExperienceJobFamilyEvent
        from experiences.job_families_v211 import job_title_digest
        self.approve_test_location(self.company)
        experience=PublicExperience.objects.get(company=self.company,source_kind='work')
        ExperienceJobFamilyEvent.objects.create(experience=experience,reviewer=self.staff,family='tech_product_data',
            source_content_sha256=experience.content_sha256,job_title_sha256=job_title_digest(experience.job_title),
            reason='Synthetic job family review for browser interaction.')
        flags = {**self.flags, 'JOBIEW_PUBLIC_DESIGN_V236_ENABLED':'1',
                 'JOBIEW_HOMEPAGE_PUBLIC_ENABLED':'1',
                 'JOBIEW_STAGING_RELEASED_AI_PREVIEW_ENABLED':'0',
                 'JOBIEW_DISCOVERY_INDEX_V229_ENABLED':'0'}
        with patch.dict('os.environ', flags), patch(
                'companies.profile_v210.staff_observed_history',
                side_effect=AssertionError('Public must never query staff history')):
            for width in (1280, 390):
                with self.subTest(width=width), self.browser_page(width, 844) as page:
                    page.context.clear_cookies()
                    errors = []
                    page.on('pageerror', lambda error: errors.append(str(error)))
                    self.open_page(page, reverse('company-index'),
                                   screenshot_name=f'public-home-{width}')
                    page.locator('#search').fill(self.company.display_name)
                    page.locator('#search').press('Enter')
                    page.wait_for_url('**/?*q=*')
                    self.assertEqual(page.locator('#list article.company').count(), 1)
                    self.assertIn('q=', page.url)
                    self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'), width + 3)
                    profile = reverse('company-detail', args=[self.company.pk])
                    page.locator('.company-name-link').click()
                    self.assertTrue(page.url.endswith(profile))
                    self.assertEqual(page.locator('.profile-axes li').count(), 12)
                    self.assertEqual(page.locator('#staff-history-json-v222').count(), 0)
                    self.assertEqual(page.locator('.profile-overview-card').count(), 2)
                    self.assertEqual(page.locator('.reference-trend-card').count(), 0)
                    self.assertTrue(page.locator('.profile-compare-action').is_visible())
                    self.assertIn('تجربهٔ مؤثر در امتیاز',page.locator('.profile-overview-v247').inner_text())
                    self.assertEqual(page.locator('.data-guide-grid .data-guide-card').count(), 8)
                    self.assertEqual(page.locator('.company-summary-score .summary-source-score').count(),4)
                    self.assertEqual(page.locator('.source-tabs-v251 [aria-disabled=true]').count(),4)
                    self.assertEqual(page.locator('.radial-axis-v251').count(),12)
                    self.assertEqual(page.locator('a[href^="/internal/"]').count(), 0)
                    overflow = page.evaluate("""() => [...document.querySelectorAll('body *')]
                        .filter(el => { const r=el.getBoundingClientRect();return r.width>0 &&
                            (r.right>innerWidth+3 || r.left < -3) && getComputedStyle(el).position!=='fixed'; })
                        .slice(0,15).map(el=>[el.tagName,el.id,String(el.className).slice(0,80),
                            Math.round(el.getBoundingClientRect().width)])""")
                    self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'), width + 3, str(overflow))
                    page.screenshot(path=str(Path(os.environ.get(
                        'JOBIEW_BROWSER_SCREENSHOT_DIR', '/tmp/jobiew-v224-browser-ci')) /
                        f'public-profile-{width}.png'), full_page=True, animations='disabled')
                    page.evaluate('window.profileReferenceSentinel=252')
                    page.locator('.family-chips-v251 a[href*="family=tech_product_data"]').click()
                    page.wait_for_url('**/*family=tech_product_data*')
                    self.assertEqual(page.evaluate('window.profileReferenceSentinel'),252)
                    self.assertEqual(page.locator('.family-chips-v251 a[aria-current="true"]').count(),1)
                    self.assertIn('family=tech_product_data', page.url)
                    page.locator('.profile-compare-action').click()
                    self.assertIn('family=tech_product_data', page.url)
                    self.assertEqual(page.locator('.matrix-wrap tbody tr').count(), 6)
                    self.assertEqual(errors, [], '\n'.join(errors))


    def test_operational_admin_desktop_mobile_and_single_review(self):
        from unittest.mock import patch
        from criteria_v2.engine_v207 import story_digest, story_from_experience
        from criteria_v2.management.commands.stage_dual6_checkpoint_v218 import stage_one
        from criteria_v2.models import CriteriaAnalysis, CriteriaScoreReviewEvent, CriteriaCompanyReleaseEvent
        from experiences.models import ExperienceReviewEvent
        exp=PublicExperience.objects.create(company=self.company,source_kind='work',
            title='Synthetic admin review',body='پرداخت حقوق مرتب بود و قرارداد روشن بود. در زمان همکاری، پرداخت‌ها منظم بود و سایر موارد را تجربه نکردم.',
            source_url='https://example.test/admin-v246',source_site='example.test',
            content_sha256='e'*64)
        stage_one({'experience_id':exp.pk,'company_id':self.company.pk,'kind':'work',
            'source_content_sha256':exp.content_sha256,
            'story_sha256':story_digest(story_from_experience(exp)),
            'review_status':'unverified_private_proposal','model_name':'synthetic-admin-v246',
            'prediction':{'detected_kind':'work','kind_confidence':95,
                'dimensions':{axis.key: {'score':8 if index==0 else None,
                    'confidence':90 if index==0 else 0,
                    'evidence':'پرداخت حقوق مرتب بود' if index==0 else '',
                    'explanation':'شاهد صریح پرداخت حقوق' if index==0 else 'شاهدی در این محور وجود ندارد'}
                    for index,axis in enumerate(axes_for('work'))}}})
        run=CriteriaAnalysis.objects.get(experience=exp)
        flags={**self.flags,'JOBIEW_PRIVATE_PILOT_DASHBOARD_ENABLED':'1'}
        with patch.dict(os.environ,flags):
            for width in (1280,390):
                with self.subTest(width=width), self.browser_page(width,844) as page:
                    urls=[
                        ('admin-home',reverse('admin:index')),
                        ('admin-queue',reverse('admin:companies_company_checkpoint_queue')),
                        ('admin-workflow',reverse('admin:companies_company_workflow',args=[self.company.pk])),
                        ('admin-release',reverse('admin:companies_company_checkpoint_release',args=[self.company.pk])),
                        ('admin-review',reverse('admin:companies_company_checkpoint_bulk',args=[self.company.pk])+'?focus='+str(run.pk))]
                    for name,url in urls:
                        response=page.goto(self.live_server_url+url,wait_until='load')
                        self.assertEqual(response.status,200,url)
                        self.assertEqual(page.locator('.jw-admin').count(),1)
                        self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),width+2,name)
                        directory=Path(os.environ.get('JOBIEW_BROWSER_SCREENSHOT_DIR','/tmp/jobiew-v224-browser-ci'))
                        directory.mkdir(parents=True,exist_ok=True)
                        page.screenshot(path=str(directory/(name+'-'+str(width)+'.png')),full_page=True,animations='disabled')
                    self.assertEqual(page.locator('input[name="selected"]').count(),1)
                    self.assertTrue(page.locator('input[name="selected"]').is_checked())
                    self.assertIn('بررسی همین تجربه',page.locator('body').inner_text())
        self.assertFalse(CriteriaScoreReviewEvent.objects.exists())
        # Complete the actual UI journey only in the disposable SQLite test DB.
        with patch.dict(os.environ,flags), self.browser_page(390,844) as page:
            focus=reverse('admin:companies_company_checkpoint_bulk',args=[self.company.pk])+'?focus='+str(run.pk)
            page.goto(self.live_server_url+focus,wait_until='load')
            page.locator('input[name="confirm_reviewed"]').check()
            page.locator('input[name="confirm_private"]').check()
            page.locator('#review-note').fill('متن و شواهد پروندهٔ مصنوعی به دقت بررسی شد.')
            page.locator('#bulk-approve-v223 button[type="submit"]').click()
            self.assertIn('/workflow/',page.url)
            self.assertEqual(page.locator('[data-next-step]').get_attribute('data-next-step'),'identity')
            page.locator('[data-next-step] a.primary').click()
            page.locator('input[name="verify_identity"]').check()
            page.locator('input[name="verify_tech"]').check()
            page.locator('input[name="confirm_evidence"]').check()
            page.locator('button[type="submit"]').last.click()
            self.assertIn('/checkpoint/release/',page.url)
            page.locator('#publication-state a.primary').click()
            page.locator('input[name="confirm_manual"]').check()
            page.locator('button[name="action"][value="standard"]').click()
            self.assertIn('/checkpoint/release/',page.url)
            self.assertIn('فقط مدرک حقوق منبع باقی مانده',page.locator('#publication-state').inner_text())
            self.assertEqual(page.locator('#publish-form').count(),0)
            page.locator('#publication-state a.primary').click()
            self.assertFalse(page.locator('input[name="selected"]').is_checked())
            page.locator('button[data-select="all"]').click()
            self.assertIn('1 از 1',page.locator('[data-selected-count]').inner_text())
            self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),392)
            directory=Path(os.environ.get('JOBIEW_BROWSER_SCREENSHOT_DIR','/tmp/jobiew-v224-browser-ci'))
            page.screenshot(path=str(directory/'admin-rights-mobile.png'),full_page=True,animations='disabled')
            page.locator('input[name="rights_document_url"]').fill('https://example.test/synthetic-licence')
            page.locator('input[name="confirm_manual"]').check()
            page.locator('button[name="action"][value="rights"]').click()
            self.assertIn('/checkpoint/release/',page.url)
            self.assertIn('1 پرونده آمادهٔ انتشار است',page.locator('#publication-state').inner_text())
            self.assertEqual(page.locator('#publish-form').count(),1)
            page.screenshot(path=str(directory/'admin-release-ready-mobile.png'),full_page=True,animations='disabled')
        # Playwright's sync API owns an event loop while the browser is open.
        # Inspect the DB only after the browser context has exited.
        self.assertEqual(ExperienceReviewEvent.objects.filter(review_field='copyright').count(),1)
        self.assertEqual(CriteriaScoreReviewEvent.objects.count(),1)
        self.assertFalse(CriteriaCompanyReleaseEvent.objects.exists())


    def test_home_many_rows_and_released_score_stay_inside_reference_workspace(self):
        from unittest.mock import patch
        self.approve_test_location(self.company)
        from companies.public_scorecard_v210 import blank_source
        from companies.discovery_v211 import discovery_context
        for index in range(23):
            company=Company.objects.create(id='v248-row-'+str(index),
                display_name='شرکت آزمایشی با عنوان طولانی برای تست واکنش‌گرایی '+str(index),
                source_name='synthetic',source_url='https://example.test/v248-'+str(index))
            self.approve_test_location(company)
        ai=blank_source('work')
        ai.update(available=True,coverage_count=2,scored_axes=2)
        ai['axes'][0].update(score=7.5,count=2,sufficiency='partial')
        ai['axes'][1].update(score=6.0,count=1,sufficiency='partial')
        def fixture_context(request, **kwargs):
            result=discovery_context(request, **kwargs)
            result['scorecards']={self.company.pk:{'sources':{'ai':ai}}}
            return result
        flags={**self.flags,'JOBIEW_PUBLIC_DESIGN_V236_ENABLED':'1',
               'JOBIEW_HOMEPAGE_PUBLIC_ENABLED':'1','JOBIEW_DISCOVERY_INDEX_V229_ENABLED':'0',
               'JOBIEW_STAGING_RELEASED_AI_PREVIEW_ENABLED':'0'}
        with patch.dict(os.environ,flags),patch('companies.home_v210.discovery_context',side_effect=fixture_context):
            for width in (1440,1280,1024,390):
                with self.subTest(width=width),self.browser_page(width,844) as page:
                    page.context.clear_cookies()
                    page.goto(self.live_server_url+reverse('company-index'))
                    self.assertEqual(page.locator('#list article.company').count(),24)
                    self.assertEqual(page.locator('.home-source-note-v248').count(),1)
                    self.assertEqual(page.locator('.score-main-v248').count(),1)
                    self.assertEqual(page.locator('.small-hex circle').count(),2)
                    self.assertEqual(page.locator('.small-hex.score-main-v248 text').count(),1)
                    self.assertEqual(page.locator('#compare-nav:visible,.home-compare-v248:visible').count(),1)
                    self.assertEqual(page.locator('.companypreview .miniradar').count(),48)
                    self.assertEqual(page.locator('.company-map-select,.card-axis-details').count(),0)
                    bounds=page.evaluate("""() => {
                        const list=document.querySelector('#list'), map=document.querySelector('.mapbox'),
                            panel=document.querySelector('.companies-panel'), row=list.querySelector('.company'),
                            a=map.getBoundingClientRect(), p=panel.getBoundingClientRect();
                        return {width:document.documentElement.scrollWidth, listWidth:list.clientWidth,
                            listScrollWidth:list.scrollWidth, listHeight:list.clientHeight,
                            listScrollHeight:list.scrollHeight, rowHeight:row.getBoundingClientRect().height,
                            mapTop:a.top,panelTop:p.top,mapLeft:a.left,panelRight:p.right,mapWidth:a.width,panelWidth:p.width,workspaceHeight:document.querySelector('.workspace').getBoundingClientRect().height};
                    }""")
                    self.assertLessEqual(bounds['width'],width+3,bounds)
                    self.assertLessEqual(bounds['listScrollWidth'],bounds['listWidth']+2,bounds)
                    self.assertGreater(bounds['listScrollHeight'],bounds['listHeight'],bounds)
                    self.assertLessEqual(bounds['listHeight'],550,bounds)
                    if width>900:
                        self.assertAlmostEqual(bounds['mapTop'],bounds['panelTop'],delta=2)
                        self.assertGreaterEqual(bounds['mapLeft']+2,bounds['panelRight'])
                        self.assertAlmostEqual(bounds['workspaceHeight'],680,delta=2)
                        self.assertAlmostEqual(bounds['panelWidth'],460 if width>1100 else 420,delta=3)
                        self.assertGreater(bounds['mapWidth'],bounds['panelWidth'])
                    if width == 1440:
                        directory=Path(os.environ.get('JOBIEW_BROWSER_SCREENSHOT_DIR','/tmp/jobiew-v224-browser-ci'))
                        directory.mkdir(parents=True,exist_ok=True)
                        page.screenshot(path=str(directory/'reference-home-1440.png'),full_page=False,animations='disabled')
                    trigger=page.locator('.radartrigger[data-source="ai"]').first
                    if width<=650:
                        trigger.click()
                    else:
                        trigger.hover()
                    page.locator('#radarpopup').wait_for(state='visible')
                    self.assertEqual(page.locator('#radarpopup svg').count(),1)
                    page.locator('#open').click()
                    self.assertEqual(page.locator('#handles .knob').count(),6)
                    page.keyboard.press('Escape')
                    directory=Path(os.environ.get('JOBIEW_BROWSER_SCREENSHOT_DIR','/tmp/jobiew-v224-browser-ci'))
                    directory.mkdir(parents=True,exist_ok=True)
                    page.screenshot(path=str(directory/('home-v248-many-'+str(width)+'.png')),full_page=True,animations='disabled')

    def test_reference_scored_profile_and_editorial_desktop(self):
        from unittest.mock import patch
        from companies.public_scorecard_v210 import blank_source
        def fixture_card(company, kind, family=None, **kwargs):
            ai=blank_source(kind)
            ai.update(available=True,coverage_count=15,scored_axes=6)
            for i,axis in enumerate(ai['axes']):
                axis.update(score=round(4.5+i*.6,1),count=6+i,sufficiency='sufficient')
            return {'sources':{'ai':ai,'users':blank_source(kind)}}
        from datetime import datetime, timezone as utc_timezone
        def history_fixture(company, family=None):
            result={}
            for kind in ('work','interview'):
                axes=fixture_card(company,kind)['sources']['ai']['axes']
                result[kind]={'kind':kind,'axis_labels':[a['label'] for a in axes],'points':[
                    {'captured_at':datetime(2026,11,29,6,tzinfo=utc_timezone.utc),'average':6.0,'coverage_count':15,'break_before':False,'axes':[{k:a[k] for k in ('label','score','count','sufficiency')} for a in axes]}]}
            return result
        flags={**self.flags,'JOBIEW_PUBLIC_DESIGN_V236_ENABLED':'1','JOBIEW_HOMEPAGE_PUBLIC_ENABLED':'1','JOBIEW_PUBLIC_PROOF_HISTORY_V241_ENABLED':'1','JOBIEW_DUAL6_PUBLICATION_ENABLED':'1','JOBIEW_GPT6_APPROVED_PUBLICATION_ENABLED':'1','JOBIEW_COMPANY_RELEASE_ONLY_ENABLED':'1'}
        with patch.dict(os.environ,flags),patch('companies.profile_v210.public_scorecard',side_effect=fixture_card),patch('companies.profile_v210.proof_chart_history',side_effect=history_fixture):
            with self.browser_page(1440,1000) as page:
                page.context.clear_cookies()
                page.goto(self.live_server_url+reverse('company-detail',args=[self.company.pk]))
                self.assertEqual(page.locator('.reference-radar-svg').count(),2)
                self.assertEqual(page.locator('.radar-observed-point').count(),12)
                self.assertEqual(page.locator('.reference-trend-card').count(),2)
                self.assertEqual(page.locator('#observed-history-work circle').count(),6)
                bounds=page.evaluate("""() => {let a=document.querySelector('.company-evaluation-heading'), r=document.querySelector('.reference-radar-layout-v251'), s=document.querySelector('.company-scores-panel');return {overflow:document.documentElement.scrollWidth, heading:a.clientWidth,summary:s.clientWidth,radar:r.clientWidth};}""")
                self.assertLessEqual(bounds['overflow'],1443,bounds)
                self.assertGreater(bounds['summary'],bounds['heading']*.4,bounds)
                self.assertGreater(bounds['radar'],400,bounds)
                directory=Path(os.environ.get('JOBIEW_BROWSER_SCREENSHOT_DIR','/tmp/jobiew-v224-browser-ci'))
                directory.mkdir(parents=True,exist_ok=True)
                page.screenshot(path=str(directory/'reference-profile-1440.png'),full_page=True,animations='disabled')
                for name,route in [('guide','evaluation-guide'),('method','how-it-works')]:
                    page.goto(self.live_server_url+reverse(route))
                    self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),1443)
                    page.screenshot(path=str(directory/('reference-'+name+'-1440.png')),full_page=False,animations='disabled')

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

    def test_v252_public_ajax_and_reference_controls(self):
        from unittest.mock import patch
        self.approve_test_location(self.company)
        for index in range(25):
            c=Company.objects.create(id='v252-browser-'+str(index),
                display_name='شرکت نقشه '+str(index),source_name='synthetic',
                source_url='https://example.test/v252-'+str(index))
            self.approve_test_location(c)
        Company.objects.create(id='v252-no-location',display_name='بدون مکان',
            source_name='synthetic',source_url='https://example.test/no-location')
        flags={**self.flags,'JOBIEW_PUBLIC_DESIGN_V236_ENABLED':'1','JOBIEW_HOMEPAGE_PUBLIC_ENABLED':'1',
               'JOBIEW_STAGING_RELEASED_AI_PREVIEW_ENABLED':'0','JOBIEW_DISCOVERY_INDEX_V229_ENABLED':'0'}
        stub = """
        window.maplibregl = {
          supported:()=>true,
          Map:class{constructor(){this.container=document.getElementById('home-map');window.mapConstructed=(window.mapConstructed||0)+1;}
            addControl(){} setCenter(coords){this.container.dataset.center=coords.join(',');} fitBounds(){} on(){} resize(){}},
          NavigationControl:class{}, LngLatBounds:class{extend(){}},
          Popup:class{setDOMContent(){return this;} isOpen(){return !!this.open;}},
          Marker:class{constructor(){this.element=document.createElement('button');}
            setLngLat(coords){this.coords=coords;return this;} setPopup(p){this.popup=p;return this;}
            addTo(map){map.container.appendChild(this.element);return this;}
            remove(){this.element.remove();} getElement(){return this.element;}
            getLngLat(){return this.coords;} getPopup(){return this.popup;}
            togglePopup(){this.popup.open=!this.popup.open;return this;}}
        };
        """
        with patch.dict(os.environ,flags),self.browser_page(1440,1000) as page:
            page.context.clear_cookies()
            page.route('https://unpkg.com/maplibre-gl@5.6.0/dist/maplibre-gl.js',lambda route:route.fulfill(content_type='application/javascript',body=stub))
            page.route('https://unpkg.com/maplibre-gl@5.6.0/dist/maplibre-gl.css',lambda route:route.fulfill(content_type='text/css',body='#home-map button{width:24px;height:24px}'))
            page.goto(self.live_server_url+reverse('company-index'))
            page.locator('#home-map [role="button"]').first.wait_for(state='visible')
            self.assertEqual(page.locator('#home-map [role="button"]').count(),24)
            row=page.locator('#list article.company').first
            row.locator('.company-rating-counts').click()
            self.assertIn('selected',row.get_attribute('class'))
            self.assertEqual(page.locator('#home-map [aria-pressed="true"]').count(),1)
            page.locator('#home-map [role="button"]').last.click()
            self.assertIn('selected',page.locator('#list article.company').last.get_attribute('class'))
            page.evaluate("window.referenceNavigationSentinel=252")
            self.assertEqual(page.locator('#sort option').all_text_contents(),[
                'بیشترین تجربهٔ کاربران','بالاترین امتیاز کاربران',
                'بیشترین متن تحلیل‌شده','بالاترین امتیاز تحلیل متن‌ها'])
            self.assertEqual(page.locator('#sort option:disabled').count(),2)
            page.locator('.pagination a').last.click()
            page.wait_for_url('**/*page=2*')
            self.assertEqual(page.evaluate('window.referenceNavigationSentinel'),252)
            self.assertEqual(page.locator('#list article.company').count(),2)
            page.locator('#home-map [role="button"]').first.wait_for(state='visible')
            self.assertEqual(page.locator('#home-map [role="button"]').count(),2)
            self.assertEqual(page.evaluate('window.mapConstructed'),1)
            page.locator('#open').click()
            self.assertEqual(page.locator('#handles .knob').count(),6)
            page.locator('#axis-enabled-0').check()
            self.assertEqual(page.locator('#mobile-axis-controls select').first.input_value(),'5')
            # Drag a genuine SVG handle to the end of its ray, without
            # injecting a value into the form or disabling CSP.
            handle=page.locator('#handles .knob').first
            start=handle.bounding_box()
            target=page.locator('#hex').evaluate("(el)=>{const p=new DOMPoint(180,50).matrixTransform(el.getScreenCTM());return {x:p.x,y:p.y};}")
            page.mouse.move(start['x']+start['width']/2,start['y']+start['height']/2)
            page.mouse.down()
            page.mouse.move(target['x'],target['y'],steps=8)
            page.mouse.up()
            self.assertEqual(page.locator('#mobile-axis-controls select').first.input_value(),'10')
            page.locator('#handles .knob').first.focus()
            page.keyboard.press('End')
            self.assertEqual(page.locator('#mobile-axis-controls select').first.input_value(),'10')
            page.locator('#apply').click()
            page.wait_for_url(lambda url: 'min_'+axes_for('work')[0].key+'=10' in url)
            self.assertEqual(page.evaluate('window.referenceNavigationSentinel'),252)
            self.assertEqual(page.locator('#list article.company').count(),0)
            page.locator('.clear-filter-link').click()
            page.wait_for_url(lambda url: 'min_' not in url)
            page.locator('[data-mode="interview"]').click()
            page.wait_for_url('**/*mode=interview*')
            self.assertEqual(page.evaluate('window.referenceNavigationSentinel'),252)
            self.assertEqual(page.locator('#family-field').count(),0)
            page.locator('[data-mode="work"]').click()
            page.wait_for_url('**/*mode=work*')
            page.locator('#search').fill('بدون مکان')
            page.wait_for_url(lambda url: 'q='+quote('بدون مکان').replace('%20','+') in url or 'q='+quote('بدون مکان') in url)
            self.assertEqual(page.locator('#list article.company').count(),0)
            self.assertEqual(page.evaluate('window.referenceNavigationSentinel'),252)
