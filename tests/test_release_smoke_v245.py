"""Offline unit coverage of the post-deploy read-only smoke, no network."""
import importlib.util
import json
import unittest
from pathlib import Path

spec=importlib.util.spec_from_file_location('smoke_v245',Path(__file__).resolve().parents[1]/'scripts'/'smoke_public_v245.py')
smoke=importlib.util.module_from_spec(spec)
spec.loader.exec_module(smoke)


class ReleaseSmokeV245Tests(unittest.TestCase):
    def fake(self, origin, path):
        if path.startswith('/internal/') or path.endswith('/vote/'):
            return 404,{},b''
        headers={'Content-Type':'text/html','Cache-Control':'private, no-store'}
        if path=='/':
            body=b'class="home-v210" home_v248.css home-source-note-v248 reference_v251.css data-reference-interactions="252" home_reference_v252.js home_reference_v252.css id="home-discovery-v252"'
        elif path.startswith('/compare/'):
            body=b'class="compare-v210"'
        elif path.startswith('/companies/'):
            body=b'class="company-v210" data-profile-interactions="252" reference_v251.css profile_reference_v251.css'
        elif path=='/evaluation-guide/':
            body=b'evaluation_guide_v210.js'
        elif path=='/how-it-works/':
            body=b'how_it_works_v210.js'
        elif path=='/api/locations.geojson':
            body=b'{"type":"FeatureCollection","features":[]}'
        elif path.startswith('/api/companies/'):
            body=json.dumps({'user_voting_available':False,'sources':{
                'ai':{'axes':[{}]*6},'users':{'available':False,'axes':[{}]*6}}}).encode()
        elif path.startswith('/static/'):
            headers={'Content-Type':'text/css' if path.endswith('.css') else 'application/javascript'}
            body=b'asset'
        else:
            return 404,{},b''
        return 200,headers,body

    def test_pass_has_no_origin_company_or_acceptance_claim(self):
        report=smoke.run('https://example.test','private-id',reader=self.fake)
        self.assertTrue(report['http_smoke_passed'])
        self.assertFalse(report['user_acceptance_verified'])
        self.assertFalse(report['real_source_rights_verified'])
        self.assertNotIn('private-id',str(report))
        self.assertNotIn('example.test',str(report))

    def test_redirect_private_history_and_missing_asset_fail(self):
        def broken(origin,path):
            if path=='/':
                return 302,{},b''
            if path.startswith('/companies/') and not path.endswith('/vote/'):
                return 200,{'Content-Type':'text/html','Cache-Control':'no-store'},b'class="company-v210" staff-history-json-v222'
            if path.endswith('/home_v210.js'):
                return 404,{},b''
            return self.fake(origin,path)
        report=smoke.run('https://example.test','private-id',reader=broken)
        self.assertFalse(report['http_smoke_passed'])
        for key in ('home','profile','static_js_home_v210.js'):
            self.assertFalse(report['checks'][key])

    def test_invalid_arguments_do_not_fetch(self):
        def never(*args):
            self.fail('unexpected HTTP request')
        for origin,pk in [('http://example.test','c'),('https://user:pass@example.test','c'),
                          ('https://example.test/path','c'),('https://example.test','../secret')]:
            with self.assertRaises(ValueError):
                smoke.run(origin,pk,reader=never)

    def test_home_v248_requires_current_template_and_new_stylesheet(self):
        def old_or_missing(origin,path):
            if path=='/':
                return 200,{'Content-Type':'text/html','Cache-Control':'no-store'},b'class="home-v210"'
            if path.endswith('/home_v248.css'):
                return 404,{},b''
            return self.fake(origin,path)
        report=smoke.run('https://example.test','private-id',reader=old_or_missing)
        self.assertFalse(report['http_smoke_passed'])
        self.assertFalse(report['checks']['home'])
        self.assertFalse(report['checks']['static_css_home_v248.css'])

    def test_expected_proof_history_requires_numeric_only_payload_and_real_panel(self):
        payload = {kind:{'kind':kind,'axis_labels':['label']*6,'points':[]}
                   for kind in ('work','interview')}
        def fixture(origin,path):
            if path.startswith('/companies/') and not path.endswith('/vote/'):
                body = (b'class="company-v210" data-profile-interactions="252" reference_v251.css profile_reference_v251.css reference-trend-card observed-history '
                        b'<script id="proof-history-json-v241" type="application/json">'
                        +json.dumps(payload).encode()+b'</script>')
                return 200,{'Content-Type':'text/html','Cache-Control':'no-store'},body
            return self.fake(origin,path)
        self.assertTrue(smoke.run('https://example.test','id',reader=fixture,
                                  expect_proof_history=True)['http_smoke_passed'])
        self.assertFalse(smoke.run('https://example.test','id',reader=fixture)['http_smoke_passed'])
        payload['work']['private_extra']='not permitted'
        self.assertFalse(smoke.run('https://example.test','id',reader=fixture,
                                   expect_proof_history=True)['checks']['profile'])
