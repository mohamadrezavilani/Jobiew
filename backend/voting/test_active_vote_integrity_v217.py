"""Guard current vote pointers against cross-account ownership spoofing."""
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from companies.models import Company
from criteria_v2.registry import axes_for
from voting.aggregate_v214 import aggregate_verified_active_votes
from voting.models import ActiveVote, IdentityVerification, VoteRevision
from voting.six_votes_v213 import cast_six_vote


class ActiveVoteIntegrityV217Tests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            id='vote-owner-v217', display_name='شرکت آزمون صحت مالک رأی',
            source_name='test', source_url='https://example.test/v217-owner',
            identity_status='verified', tech_status='verified', vote_enabled=True,
        )
        User = get_user_model()
        cls.alice = User.objects.create_user(
            username='v217-alice', password='test-only',
        )
        cls.bob = User.objects.create_user(
            username='v217-bob', password='test-only',
        )
        cls.axis = axes_for('work')[0].key

    def vote(self, user, score, identifier):
        scores = {axis.key:None for axis in axes_for('work')}
        scores[self.axis] = score
        return VoteRevision.objects.create(
            user=user, company=self.company,
            scores=scores, criteria_version='six_v213',
            source_kind='work', job_family='',
            issued_at=timezone.now(), idempotency_key=identifier,
        )

    def verified_bob(self):
        return IdentityVerification.objects.create(
            user=self.bob, status='verified',
            provider='real-provider-test-contract',
            checked_at=timezone.now() - timedelta(days=1),
            subject_digest='b' * 64,
        )

    def gates(self):
        return patch.dict('os.environ', {
            'JOBIEW_SIX_VOTING_WRITE_ENABLED':'1',
            'JOBIEW_IDENTITY_VOTE_PROVIDER_ENABLED':'1',
            'JOBIEW_IDENTITY_TRUSTED_PROVIDERS':'real-provider-test-contract',
        })

    def test_model_refuses_another_users_revision(self):
        alice_vote = self.vote(self.alice, 2, 'v217-request-alice-0001')
        with self.assertRaises(ValidationError):
            ActiveVote.objects.create(user=self.bob, revision=alice_vote)
        self.assertFalse(ActiveVote.objects.exists())

    def test_aggregate_fails_closed_even_if_raw_sql_like_update_bypassed_clean(self):
        self.verified_bob()
        alice_vote = self.vote(self.alice, 2, 'v217-request-alice-0002')
        bob_vote = self.vote(self.bob, 9, 'v217-request-bob-00002')
        ActiveVote.objects.create(user=self.bob, revision=bob_vote)
        with self.gates():
            good = aggregate_verified_active_votes(self.company, 'work')
        self.assertEqual(good['coverage_count'], 1)
        self.assertEqual(good['axes'][0]['score'], 9)

        # Django QuerySet.update intentionally bypasses model clean() and save().
        ActiveVote.objects.filter(user=self.bob).update(revision=alice_vote)
        changed = ActiveVote.objects.get(user=self.bob)
        with self.assertRaises(ValidationError):
            changed.full_clean()
        with self.gates():
            blocked = aggregate_verified_active_votes(self.company, 'work')
        self.assertEqual(blocked['coverage_count'], 0)
        self.assertIsNone(blocked['axes'][0]['score'])
        self.assertEqual(blocked['axes'][0]['count'], 0)
        self.assertEqual(blocked['axes'][0]['distribution'], {
            '1-4': 0, '5-7': 0, '8-10': 0,
        })

    def test_ordinary_verified_cast_still_updates_same_account_pointer(self):
        self.verified_bob()
        scores = {axis.key:None for axis in axes_for('work')}
        scores[self.axis] = 8
        with self.gates():
            revision, replayed = cast_six_vote(
                user=self.bob, company_id=self.company.pk,
                scores=scores, source_kind='work',
                idempotency_key='v217-valid-request-0001',
            )
            aggregate = aggregate_verified_active_votes(self.company, 'work')
        self.assertFalse(replayed)
        self.assertEqual(ActiveVote.objects.get(user=self.bob).revision_id, revision.pk)
        self.assertEqual(aggregate['coverage_count'], 1)
        self.assertEqual(aggregate['axes'][0]['score'], 8)
