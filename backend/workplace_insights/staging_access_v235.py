"""Defense in depth for isolated real-score staging, not a public cutover.

The production application is unchanged when the explicit real-score staging
switch is off. The reverse proxy must still protect staging and static assets.
"""
import os

from django.conf import settings
from django.http import HttpResponseForbidden, HttpResponseNotFound
from django.urls import reverse

from companies.homepage_preview_v219 import isolated_staging_ai_preview_allowed


def _private(response):
    response['Cache-Control'] = 'private, no-store, no-cache, must-revalidate'
    response['X-Robots-Tag'] = 'noindex, nofollow, noarchive'
    response['Referrer-Policy'] = 'no-referrer'
    return response


class StagingAccessMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # DEBUG is used by disposable synthetic tests; production staging
        # configuration is required to have DEBUG=False by its preflight.
        if (settings.DEBUG or
                os.environ.get('JOBIEW_STAGING_RELEASED_AI_PREVIEW_ENABLED', '0') != '1'):
            return self.get_response(request)
        expected = os.environ.get('JOBIEW_HOMEPAGE_STAGING_HOST', '').strip().lower()
        public = os.environ.get('JOBIEW_HOMEPAGE_PUBLIC_HOST', '').strip().lower()
        hosts = [str(host).lower() for host in settings.ALLOWED_HOSTS]
        if (not expected or not public or expected == public
                or hosts != [expected] or any(c in expected for c in ('*', '/', ':'))
                or expected.startswith('.')
                or request.get_host().lower() != expected
                or not request.is_secure()
                or not isolated_staging_ai_preview_allowed()):
            return _private(HttpResponseNotFound('Isolated staging unavailable'))
        # Allow only the standard admin sign-in form for anonymous visitors.
        # Django retains its own CSRF, staff and login checks on this route.
        if request.path_info == reverse('admin:login'):
            return _private(self.get_response(request))
        user = request.user
        if not (user.is_authenticated and user.is_active and user.is_staff
                and user.has_perm('companies.view_company')):
            return _private(HttpResponseForbidden('Staff company-view permission required'))
        return _private(self.get_response(request))
