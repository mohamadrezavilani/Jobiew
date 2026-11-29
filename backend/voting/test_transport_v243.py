"""Synthetic isolated test URL only; production routing stays closed."""
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.http import QueryDict
from django.middleware.csrf import get_token
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import path, resolve, Resolver404
from django.utils import timezone
from companies.models import Company
from criteria_v2.registry import axes_for
from voting.models import IdentityVerification, VoteRevision, ActiveVote
from voting.services import VoteDenied
from voting.transport_v243 import parse_vote_form, submit_candidate, transport_ready

urlpatterns = [path('synthetic-vote/<str:pk>/', submit_candidate)]
MODULE = 'voting.transport_v243'
FLAGS = {'JOBIEW_PUBLIC_VOTE_TRANSPORT_V243_ENABLED':'1',
         'JOBIEW_IDENTITY_BINDING_INTERNAL_ENABLED':'1',
         'JOBIEW_SIX_VOTING_WRITE_ENABLED':'1',
         'JOBIEW_IDENTITY_VOTE_PROVIDER_ENABLED':'1',
         'JOBIEW_IDENTITY_TRUSTED_PROVIDERS':'ci-verified-test-issuer',
         'JOBIEW_IDENTITY_PERSON_HMAC_KEY_HEX':'ab'*32}


class VoteTransportV243Tests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='transport-v243')
        self.company = Company.objects.create(id='transport-v243-company',
            display_name='شرکت آزمون',source_name='test',source_url='https://example.test/v243',
            vote_enabled=True,identity_status='verified',tech_status='verified')
        IdentityVerification.objects.create(user=self.user,status='verified',
            provider='ci-verified-test-issuer',checked_at=timezone.now(),subject_digest='a'*64)
        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(self.user)
        self.url='/synthetic-vote/'+self.company.pk+'/'
        self.data={'kind':'work','family':'tech_product_data','confirm':'yes',
            'idempotency_key':'transport-v243-request-01',
            **{'score_'+a.key:('8' if i==0 else '') for i,a in enumerate(axes_for('work'))}}
        req=RequestFactory().get('/')
        self.token=get_token(req)
        self.client.cookies['csrftoken']=req.META['CSRF_COOKIE']

    def post(self, data=None, **kwargs):
        return self.client.post(self.url, self.data if data is None else data,
            content_type='application/x-www-form-urlencoded',
            secure=True, HTTP_X_CSRFTOKEN=self.token,
            HTTP_ORIGIN='https://testserver', **kwargs)

    def encoded(self, data=None):
        from urllib.parse import urlencode
        return urlencode(self.data if data is None else data)

    def test_real_production_urlconf_has_no_vote_route(self):
        with self.assertRaises(Resolver404):
            resolve('/companies/'+self.company.pk+'/vote/')
        with self.assertRaises(Resolver404):
            resolve(self.url)
        with patch.dict('os.environ',FLAGS):
            self.assertFalse(transport_ready())

    @override_settings(ROOT_URLCONF=__name__)
    def test_provider_absent_even_with_all_flags_and_valid_identity(self):
        with patch.dict('os.environ',FLAGS):
            self.assertEqual(self.post(self.encoded()).status_code,404)
        self.assertEqual(VoteRevision.objects.count(),0)

    @override_settings(ROOT_URLCONF=__name__)
    def test_synthetic_adapter_only_valid_csrf_verified_post_and_replay(self):
        with patch.dict('os.environ',FLAGS), patch(MODULE+'.PROVIDER_ADAPTER_IMPLEMENTED',True):
            self.assertEqual(self.client.get(self.url,secure=True).status_code,405)
            self.assertEqual(self.client.post(self.url,self.encoded(),secure=True,
                content_type='application/x-www-form-urlencoded').status_code,403)
            first=self.post(self.encoded())
            self.assertEqual(first.status_code,201)
            self.assertEqual(first.json(),{'accepted':True,'replayed':False})
            self.assertIn('no-store',first['Cache-Control'])
            repeat=self.post(self.encoded())
            self.assertEqual(repeat.status_code,200)
            self.assertEqual(repeat.json(),{'accepted':True,'replayed':True})
            IdentityVerification.objects.filter(user=self.user).update(status='rejected')
            self.assertEqual(self.post(self.encoded()).status_code,409)
        self.assertEqual(VoteRevision.objects.count(),1)
        self.assertEqual(ActiveVote.objects.count(),1)

    @override_settings(ROOT_URLCONF=__name__)
    def test_strict_fields_reject_identity_data_and_repeated_scores(self):
        with patch.dict('os.environ',FLAGS), patch(MODULE+'.PROVIDER_ADAPTER_IMPLEMENTED',True):
            for bad in (self.encoded({**self.data,'subject_digest':'a'*64}),
                        self.encoded()+'&kind=work',
                        self.encoded({**self.data,'confirm':'no'}),
                        self.encoded({**self.data,'family':'unknown'})):
                r=self.post(bad)
                self.assertEqual(r.status_code,400)
                self.assertEqual(r.json(),{'error':'invalid_form'})
        self.assertEqual(VoteRevision.objects.count(),0)

    def test_parser_rejects_no_scores_and_cross_kind_family(self):
        from urllib.parse import urlencode
        for kind in ('work','interview'):
            data={'kind':kind,'family':'tech_product_data','confirm':'yes',
                  'idempotency_key':'request-1234567890',
                  **{'score_'+a.key:'' for a in axes_for(kind)}}
            with self.assertRaises(VoteDenied):
                parse_vote_form(QueryDict(urlencode(data)))
