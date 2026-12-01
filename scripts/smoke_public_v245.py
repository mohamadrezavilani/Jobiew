#!/usr/bin/env python3
"""Anonymous HTTPS post-deployment smoke. GET only, no cookies or redirects.

This verifies route shape, asset availability and closed endpoints, not legal
rights, real capacity, user acceptance or full privacy. No response content,
company identifiers, hostnames, query strings or exception messages are logged.
"""
import argparse
import json
import re
import ssl
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, quote
from urllib.request import Request, build_opener, HTTPRedirectHandler, HTTPSHandler

MAX_BYTES = 2 * 1024 * 1024
TIMEOUT = 10


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def checked_origin(value):
    parsed=urlsplit(value)
    if (parsed.scheme!='https' or not parsed.hostname or parsed.username or parsed.password
            or parsed.path not in ('','/') or parsed.query or parsed.fragment
            or parsed.port not in (None,443)
            or not re.fullmatch(r'[A-Za-z0-9.-]+',parsed.hostname)):
        raise ValueError('HTTPS origin required')
    return 'https://'+parsed.netloc


def fetch(origin, path):
    opener=build_opener(NoRedirect(), HTTPSHandler(context=ssl.create_default_context()))
    request=Request(origin+path,headers={'User-Agent':'Jobiew-release-smoke/245','Accept-Encoding':'identity'})
    try:
        with opener.open(request,timeout=TIMEOUT) as response:
            body=response.read(MAX_BYTES+1)
            if len(body)>MAX_BYTES:
                raise ValueError('response too large')
            return response.status,response.headers,body
    except HTTPError as exc:
        try:
            return exc.code,exc.headers,b''
        finally:
            exc.close()


def run(origin, company_id, *, reader=fetch):
    origin=checked_origin(origin)
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,24}',company_id):
        raise ValueError('Invalid company ID')
    pk=quote(company_id,safe='')
    checks={}
    def check(name,path,predicate):
        try:
            status,headers,body=reader(origin,path)
            checks[name]=bool(predicate(status,headers,body))
        except (OSError,ValueError,URLError,TypeError,KeyError):
            checks[name]=False

    def html(marker, *, private_check=False):
        def validate(status,headers,body):
            if status!=200 or 'text/html' not in headers.get('Content-Type','') or marker not in body:
                return False
            if private_check:
                return ('no-store' in headers.get('Cache-Control','')
                    and b'href="/internal/' not in body
                    and b'staff-history-json-v222' not in body
                    and b'proof-history-json-v241' not in body)
            return True
        return validate

    def home_v248(status, headers, body):
        return (html(b'class="home-v210"', private_check=True)(status, headers, body)
                and b'home_v248.css' in body and b'home-source-note-v248' in body)
    check('home','/',home_v248)
    check('profile','/companies/'+pk+'/',html(b'class="company-v210"',private_check=True))
    check('compare','/compare/?c='+pk,html(b'class="compare-v210"',private_check=True))
    check('guide','/evaluation-guide/',html(b'evaluation_guide_v210.js'))
    check('method','/how-it-works/',html(b'how_it_works_v210.js'))

    def geojson(status,headers,body):
        if status!=200 or 'no-store' not in headers.get('Cache-Control',''):
            return False
        data=json.loads(body)
        return isinstance(data,dict) and data.get('type')=='FeatureCollection' and isinstance(data.get('features'),list)

    def scorecard(status,headers,body):
        if status!=200 or 'no-store' not in headers.get('Cache-Control',''):
            return False
        data=json.loads(body)
        sources=data['sources']
        return (data['user_voting_available'] is False and set(sources)=={'ai','users'}
                and len(sources['ai']['axes'])==6 and len(sources['users']['axes'])==6
                and sources['users']['available'] is False)
    check('map_api','/api/locations.geojson',geojson)
    check('scorecard_work','/api/companies/'+pk+'/scorecard/?kind=work',scorecard)
    check('scorecard_interview','/api/companies/'+pk+'/scorecard/?kind=interview',scorecard)
    check('private_home_closed','/internal/home-v210-preview/',lambda s,h,b:s in (403,404))
    check('private_profile_closed','/internal/companies/'+pk+'/profile-v210/',lambda s,h,b:s in (403,404))
    check('vote_route_closed','/companies/'+pk+'/vote/',lambda s,h,b:s==404)
    for filename,kind in [('css/home_v210.css','text/css'),('css/home_v248.css','text/css'),('css/profile_v210.css','text/css'),
                           ('js/home_v210.js','javascript'),('js/profile_v210.js','javascript')]:
        check('static_'+filename.replace('/','_'),'/static/companies/'+filename,
              lambda s,h,b,k=kind:s==200 and k in h.get('Content-Type','') and bool(b))
    return {'checks':checks,'http_smoke_passed':all(checks.values()),
            'user_acceptance_verified':False,'real_source_rights_verified':False,
            'load_test_performed':False,'writes_performed':False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--origin',required=True)
    parser.add_argument('--company-id',required=True)
    opts=parser.parse_args()
    try:
        report=run(opts.origin,opts.company_id)
    except (ValueError,TypeError):
        print(json.dumps({'http_smoke_passed':False,'error':'INVALID_ARGUMENT'}))
        return 1
    print(json.dumps(report,sort_keys=True))
    return 0 if report['http_smoke_passed'] else 1


if __name__=='__main__':
    raise SystemExit(main())
