"""Closed identity lifecycle tests. All subjects and keys are synthetic."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.db import connection, connections, close_old_connections
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from voting.identity_binding_v239 import bind_verified_subject, revoke_bound_identity
from voting.identity_digest_v219 import IdentityBindingUnavailable, fingerprint_verified_person
from voting.models import IdentityVerification
from voting.admin import IdentityVerificationAdmin
from django.contrib import admin

FLAGS = {'JOBIEW_IDENTITY_BINDING_INTERNAL_ENABLED':'1',
         'JOBIEW_IDENTITY_VOTE_PROVIDER_ENABLED':'1',
         'JOBIEW_IDENTITY_TRUSTED_PROVIDERS':'ci-synthetic-issuer',
         'JOBIEW_IDENTITY_PERSON_HMAC_KEY_HEX':'ab'*32}
SUBJECT = 'synthetic-canonical-subject-001'


class IdentityBindingV239Tests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='binding-a')
        self.other = get_user_model().objects.create_user(username='binding-b')

    def bind(self, user=None, **kwargs):
        return bind_verified_subject(**{
            'user':self.user if user is None else user, 'provider':'ci-synthetic-issuer',
            'verified_canonical_subject':SUBJECT, 'verified_at':timezone.now(), **kwargs})

    def test_closed_by_default_and_rejects_untrusted_or_stale_input(self):
        for change in ({'JOBIEW_IDENTITY_BINDING_INTERNAL_ENABLED':'0'},
                       {'JOBIEW_IDENTITY_VOTE_PROVIDER_ENABLED':'0'},
                       {'JOBIEW_IDENTITY_TRUSTED_PROVIDERS':'demo'},
                       {'JOBIEW_IDENTITY_PERSON_HMAC_KEY_HEX':''}):
            with patch.dict('os.environ', {**FLAGS, **change}), self.assertRaises(IdentityBindingUnavailable):
                self.bind()
        with patch.dict('os.environ', FLAGS):
            for args in ({'provider':'untrusted'}, {'verified_at':timezone.now()-timedelta(minutes=6)},
                         {'verified_at':timezone.now()+timedelta(minutes=1)},
                         {'verified_at':timezone.now().replace(tzinfo=None)},
                         {'user':AnonymousUser()}):
                with self.assertRaises(IdentityBindingUnavailable) as caught:
                    self.bind(**args)
                self.assertNotIn(SUBJECT, str(caught.exception))
        self.assertFalse(IdentityVerification.objects.exists())

    def test_digest_is_reserved_across_users_and_exact_repeat_is_idempotent(self):
        with patch.dict('os.environ', FLAGS):
            self.assertTrue(self.bind())
            original = IdentityVerification.objects.get(user=self.user)
            self.assertEqual(original.subject_digest, fingerprint_verified_person(SUBJECT))
            self.assertNotIn(SUBJECT, original.subject_digest)
            self.assertFalse(self.bind())
            original.refresh_from_db()
            self.assertEqual(IdentityVerification.objects.count(), 1)
            with self.assertRaises(IdentityBindingUnavailable) as caught:
                self.bind(self.other)
            self.assertNotIn(original.subject_digest, str(caught.exception))
            with self.assertRaises(IdentityBindingUnavailable):
                self.bind(verified_canonical_subject='another-canonical-subject')
        self.assertEqual(IdentityVerification.objects.count(), 1)

    def test_empty_pending_binding_allowed_but_revocation_preserves_reservation(self):
        IdentityVerification.objects.create(user=self.user)
        with patch.dict('os.environ', FLAGS):
            self.assertTrue(self.bind())
            before = IdentityVerification.objects.get(user=self.user).subject_digest
        with patch.dict('os.environ', {'JOBIEW_IDENTITY_BINDING_INTERNAL_ENABLED':'0',
                                       'JOBIEW_IDENTITY_VOTE_PROVIDER_ENABLED':'0'}):
            self.assertTrue(revoke_bound_identity(user=self.user))
            self.assertFalse(revoke_bound_identity(user=self.user))
        record = IdentityVerification.objects.get(user=self.user)
        self.assertEqual(record.status, 'rejected')
        self.assertEqual(record.subject_digest, before)
        with patch.dict('os.environ', FLAGS):
            for user in (self.user, self.other):
                with self.assertRaises(IdentityBindingUnavailable):
                    self.bind(user)
        self.assertEqual(IdentityVerification.objects.count(), 1)

    def test_admin_never_deletes_or_displays_digest(self):
        model_admin = IdentityVerificationAdmin(IdentityVerification, admin.site)
        self.assertFalse(model_admin.has_delete_permission(None))
        self.assertFalse(model_admin.has_add_permission(None))
        self.assertFalse(model_admin.has_change_permission(None))
        self.assertIn('subject_digest', model_admin.exclude)


class IdentityBindingPostgresRaceTests(TransactionTestCase):
    def test_two_accounts_racing_same_canonical_person_only_one_wins(self):
        if connection.vendor != 'postgresql':
            self.skipTest('Real PostgreSQL unique constraint race')
        ids = [get_user_model().objects.create_user(username=f'identity-race-{i}').pk
               for i in (1, 2)]
        barrier = Barrier(2)
        def bind(pk):
            close_old_connections()
            try:
                user = get_user_model().objects.get(pk=pk)
                barrier.wait(timeout=20)
                try:
                    return bind_verified_subject(user=user, provider='ci-synthetic-issuer',
                        verified_canonical_subject=SUBJECT, verified_at=timezone.now())
                except IdentityBindingUnavailable:
                    return False
            finally:
                connections.close_all()
        with patch.dict('os.environ', FLAGS), ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(bind, pk) for pk in ids]
            self.assertEqual(sorted(job.result(timeout=45) for job in jobs), [False, True])
        self.assertEqual(IdentityVerification.objects.filter(status='verified').count(), 1)
