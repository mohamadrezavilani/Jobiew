"""Real PostgreSQL thread races for the closed six-axis vote lifecycle.

SQLite TestCase transactions cannot prove row locks. These tests intentionally
run in separate Django DB connections under TransactionTestCase.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection, connections, close_old_connections
from django.test import TransactionTestCase
from django.utils import timezone

from companies.models import Company
from criteria_v2.registry import axes_for
from voting.models import ActiveVote, IdentityVerification, VoteRevision
from voting.services import VoteDenied
from voting.six_votes_v213 import cast_six_vote


class SixVotePostgresRaceV218Tests(TransactionTestCase):
    """Two requests from one person must never create two current votes."""

    def setUp(self):
        if connection.vendor != 'postgresql':
            self.skipTest('Only real PostgreSQL can validate select_for_update races')
        self.user = get_user_model().objects.create_user(
            username='vote-race-v218', password='ci-test-only',
        )
        self.companies = []
        for index in (1, 2):
            self.companies.append(Company.objects.create(
                id=f'vote-race-v218-{index}',
                display_name=f'شرکت تست هم‌زمانی {index}',
                source_name='synthetic',
                source_url=f'https://example.test/vote-race-v218-{index}',
                vote_enabled=True, identity_status='verified',
                tech_status='verified',
            ))
        IdentityVerification.objects.create(
            user=self.user,
            status='verified',
            provider='ci-verified-test-issuer',
            checked_at=timezone.now() - timedelta(days=1),
            subject_digest='a'*64,
        )
        self.work_scores = {axis.key: None for axis in axes_for('work')}
        self.work_scores[axes_for('work')[0].key] = 8

    def concurrent_submit(self, requests):
        barrier = Barrier(2)
        user_pk = self.user.pk
        scores = dict(self.work_scores)
        def submit(request_args):
            close_old_connections()
            try:
                user = get_user_model().objects.get(pk=user_pk)
                barrier.wait(timeout=20)
                try:
                    revision, replayed = cast_six_vote(
                        user=user, source_kind='work', scores=scores,
                        company_id=request_args[0], idempotency_key=request_args[1],
                    )
                    return ('accepted', revision.pk, replayed)
                except VoteDenied:
                    return ('rejected', None, None)
            finally:
                connections.close_all()
        with patch.dict('os.environ', {
            'JOBIEW_SIX_VOTING_WRITE_ENABLED': '1',
            'JOBIEW_IDENTITY_VOTE_PROVIDER_ENABLED': '1',
            'JOBIEW_IDENTITY_TRUSTED_PROVIDERS': 'ci-verified-test-issuer',
        }):
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(submit, item) for item in requests]
                return [future.result(timeout=45) for future in futures]

    def test_duplicate_simultaneous_request_replays_single_revision(self):
        results = self.concurrent_submit([
            (self.companies[0].pk, 'race-same-request-v218'),
            (self.companies[0].pk, 'race-same-request-v218'),
        ])
        self.assertEqual([record[0] for record in results], ['accepted','accepted'])
        self.assertEqual([record[2] for record in results].count(True), 1)
        self.assertEqual([record[2] for record in results].count(False), 1)
        self.assertEqual(len({record[1] for record in results}), 1)
        self.assertEqual(VoteRevision.objects.count(), 1)
        self.assertEqual(ActiveVote.objects.count(), 1)
        self.assertEqual(ActiveVote.objects.get(user=self.user).revision.company_id,
                         self.companies[0].pk)

    def test_competing_simultaneous_companies_only_one_can_win(self):
        results = self.concurrent_submit([
            (self.companies[0].pk, 'race-company-one-v218'),
            (self.companies[1].pk, 'race-company-two-v218'),
        ])
        self.assertEqual(sorted(record[0] for record in results),
                         ['accepted', 'rejected'])
        self.assertEqual(VoteRevision.objects.count(), 1)
        self.assertEqual(ActiveVote.objects.count(), 1)
        active = ActiveVote.objects.select_related('revision').get(user=self.user)
        self.assertIn(active.revision.company_id,
                      [company.pk for company in self.companies])
        self.assertEqual(active.revision.user_id, self.user.pk)


    def test_cross_account_same_key_race_is_generic_denial_not_database_error(self):
        other = get_user_model().objects.create_user(username='vote-race-v243-other')
        IdentityVerification.objects.create(user=other, status='verified',
            provider='ci-verified-test-issuer', checked_at=timezone.now()-timedelta(days=1),
            subject_digest='b'*64)
        barrier = Barrier(2)
        def submit(user_pk, company_id):
            close_old_connections()
            try:
                user = get_user_model().objects.get(pk=user_pk)
                barrier.wait(timeout=20)
                try:
                    cast_six_vote(user=user, company_id=company_id, source_kind='work',
                        scores=self.work_scores, idempotency_key='shared-key-v243-0001')
                    return 'accepted'
                except VoteDenied:
                    return 'rejected'
            finally:
                connections.close_all()
        with patch.dict('os.environ', {
            'JOBIEW_SIX_VOTING_WRITE_ENABLED':'1',
            'JOBIEW_IDENTITY_VOTE_PROVIDER_ENABLED':'1',
            'JOBIEW_IDENTITY_TRUSTED_PROVIDERS':'ci-verified-test-issuer',
        }), ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(submit, self.user.pk, self.companies[0].pk),
                    pool.submit(submit, other.pk, self.companies[1].pk)]
            self.assertEqual(sorted(j.result(timeout=45) for j in jobs), ['accepted','rejected'])
        self.assertEqual(VoteRevision.objects.count(), 1)
        self.assertEqual(ActiveVote.objects.count(), 1)
        active = ActiveVote.objects.select_related('revision').get()
        self.assertEqual(active.user_id, active.revision.user_id)
