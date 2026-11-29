"""Closed six-vote core regression: no public endpoint without real identity provider."""
from datetime import datetime, timedelta, timezone as utc
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from companies.models import Company
from criteria_v2.registry import axes_for
from voting.models import ActiveVote, IdentityVerification, VoteRevision
from voting.services import VoteDenied
from voting.six_votes_v213 import (
    SIX_VERSION, cast_six_vote, six_voting_enabled, validate_six_scores,
)


class SixVoteV213Tests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.user = User.objects.create_user(username='vote-v213', password='unit-test-only')
        cls.other = User.objects.create_user(username='vote-v213-other', password='unit-test-only')
        cls.company1 = Company.objects.create(
            id='vote-v213-company-one', source_url='https://example.test/vote-one',
            source_name='test', display_name='شرکت اول',
            identity_status='verified', tech_status='verified', vote_enabled=True,
        )
        cls.company2 = Company.objects.create(
            id='vote-v213-company-two', source_url='https://example.test/vote-two',
            source_name='test', display_name='شرکت دوم',
            identity_status='verified', tech_status='verified', vote_enabled=True,
        )
        cls.work_scores = {axis.key: None for axis in axes_for('work')}
        cls.work_scores[axes_for('work')[0].key] = 8

    def setUp(self):
        self.flags = patch.dict('os.environ', {
            'JOBIEW_SIX_VOTING_WRITE_ENABLED': '1',
            'JOBIEW_IDENTITY_VOTE_PROVIDER_ENABLED': '1',
            'JOBIEW_IDENTITY_TRUSTED_PROVIDERS': 'approved-external-issuer',
        })
        self.flags.start()
        self.addCleanup(self.flags.stop)

    def verify(self, user=None, *, provider='approved-external-issuer', subject=None):
        user = user or self.user
        return IdentityVerification.objects.create(
            user=user, status='verified', provider=provider,
            checked_at=timezone.now() - timedelta(days=1),
            subject_digest=subject or ('a' if user.pk == self.user.pk else 'b') * 64,
        )

    def cast(self, *, user=None, company=None, scores=None, kind='work',
             key='request-unique-00001', family=None):
        return cast_six_vote(
            user=user or self.user, company_id=(company or self.company1).pk,
            source_kind=kind, scores=scores if scores is not None else self.work_scores,
            idempotency_key=key, job_family=family,
        )

    def test_feature_off_by_default_even_with_verified_identity(self):
        self.verify()
        with patch.dict('os.environ', {'JOBIEW_SIX_VOTING_WRITE_ENABLED': '0'}):
            self.assertFalse(six_voting_enabled())
            with self.assertRaises(VoteDenied):
                self.cast()
        with patch.dict('os.environ', {'JOBIEW_IDENTITY_VOTE_PROVIDER_ENABLED': '0'}):
            self.assertFalse(six_voting_enabled())
            with self.assertRaises(VoteDenied):
                self.cast()
        with patch.dict('os.environ', {'JOBIEW_IDENTITY_TRUSTED_PROVIDERS': ''}):
            self.assertFalse(six_voting_enabled())
            with self.assertRaises(VoteDenied):
                self.cast()
        self.assertFalse(VoteRevision.objects.exists())

    def test_no_self_verification_pending_fake_provider_or_missing_subject(self):
        with self.assertRaises(VoteDenied):
            self.cast()
        record = self.verify(provider='test-only')
        with self.assertRaises(VoteDenied):
            self.cast()
        record.provider = 'approved-external-issuer'
        record.subject_digest = ''
        record.save(update_fields=['provider', 'subject_digest'])
        with self.assertRaises(VoteDenied):
            self.cast()
        record.subject_digest = 'a' * 64
        record.status = 'pending'
        record.save(update_fields=['subject_digest', 'status'])
        with self.assertRaises(VoteDenied):
            self.cast()
        self.assertEqual(VoteRevision.objects.count(), 0)

    def test_accepts_exact_six_with_abstentions_and_immutable_version(self):
        self.verify()
        revision, replayed = self.cast()
        self.assertFalse(replayed)
        self.assertEqual(revision.criteria_version, SIX_VERSION)
        self.assertEqual(revision.source_kind, 'work')
        self.assertEqual(revision.job_family, '')
        self.assertEqual(revision.scores, self.work_scores)
        self.assertEqual(ActiveVote.objects.get(user=self.user).revision_id, revision.pk)
        with self.assertRaises(ValueError):
            revision.save()
        with self.assertRaises(ValueError):
            revision.delete()

    def test_idempotent_same_payload_does_not_start_another_three_month_lock(self):
        self.verify()
        first, old = self.cast()
        repeat, replay = self.cast()
        self.assertFalse(old)
        self.assertTrue(replay)
        self.assertEqual(first.pk, repeat.pk)
        self.assertEqual(VoteRevision.objects.count(), 1)
        self.assertEqual(ActiveVote.objects.count(), 1)
        bad = dict(self.work_scores)
        bad[axes_for('work')[0].key] = 4
        with self.assertRaises(VoteDenied):
            self.cast(scores=bad)
        with self.assertRaises(VoteDenied):
            self.cast(company=self.company2)
        self.assertEqual(VoteRevision.objects.count(), 1)

    def test_incorrect_kind_null_all_zero_bool_float_and_extra_axis_fail(self):
        self.verify()
        for bad in (dict.fromkeys(self.work_scores),
                    dict(self.work_scores, **{axes_for('work')[0].key:0}),
                    dict(self.work_scores, **{axes_for('work')[0].key:True}),
                    dict(self.work_scores, **{axes_for('work')[0].key:7.5}),
                    dict(self.work_scores, unapproved_axis=9)):
            with self.subTest(bad=bad), self.assertRaises(VoteDenied):
                self.cast(scores=bad)
        with self.assertRaises(VoteDenied):
            self.cast(kind='interview')
        with self.assertRaises(VoteDenied):
            self.cast(family='fake')
        with self.assertRaises(VoteDenied):
            self.cast(kind='interview', family='tech_product_data')
        self.assertEqual(VoteRevision.objects.count(), 0)

    def test_interview_and_work_have_isolated_six_axis_payloads(self):
        self.verify()
        interview = {axis.key: None for axis in axes_for('interview')}
        interview[axes_for('interview')[2].key] = 10
        vote, _ = self.cast(kind='interview', scores=interview)
        self.assertEqual(vote.source_kind, 'interview')
        self.assertEqual(vote.scores, interview)
        self.assertIsNone(vote.scores[axes_for('interview')[0].key])
        self.assertNotIn(axes_for('work')[0].key, vote.scores)

    def test_prevents_changes_within_three_calendar_months_even_same_company(self):
        self.verify()
        self.cast()
        with self.assertRaises(VoteDenied):
            self.cast(key='request-unique-00002')
        with self.assertRaises(VoteDenied):
            self.cast(company=self.company2, key='request-unique-00003')
        self.assertEqual(VoteRevision.objects.count(), 1)
        self.assertEqual(ActiveVote.objects.get(user=self.user).revision.company_id,
                         self.company1.pk)

    def test_after_three_calendar_months_switch_company_without_second_active_vote(self):
        self.verify()
        issued = datetime(2026, 1, 31, 9, tzinfo=utc.utc)
        IdentityVerification.objects.filter(user=self.user).update(
            checked_at=datetime(2026, 1, 1, tzinfo=utc.utc))
        with patch('voting.six_votes_v213.timezone.now', return_value=issued):
            first, _ = self.cast()
        with patch('voting.six_votes_v213.timezone.now',
                   return_value=datetime(2026, 4, 29, 9, tzinfo=utc.utc)):
            with self.assertRaises(VoteDenied):
                self.cast(company=self.company2, key='request-unique-00004')
        with patch('voting.six_votes_v213.timezone.now',
                   return_value=datetime(2026, 4, 30, 9, tzinfo=utc.utc)):
            second, replay = self.cast(company=self.company2,
                                      key='request-unique-00005',
                                      family='tech_product_data')
        self.assertFalse(replay)
        self.assertNotEqual(first.pk, second.pk)
        self.assertEqual(ActiveVote.objects.count(), 1)
        self.assertEqual(VoteRevision.objects.count(), 2)
        self.assertEqual(ActiveVote.objects.get(user=self.user).revision_id, second.pk)
        self.assertEqual(second.job_family, 'tech_product_data')
        self.assertEqual(first.company_id, self.company1.pk)

    def test_rejected_identity_cannot_submit_and_duplicate_subject_cannot_bind(self):
        self.verify()
        with transaction.atomic():
            with self.assertRaises(IntegrityError):
                self.verify(self.other, subject='a' * 64)
        self.assertFalse(IdentityVerification.objects.filter(user=self.other).exists())
        IdentityVerification.objects.filter(user=self.user).update(status='rejected')
        with self.assertRaises(VoteDenied):
            self.cast()
        self.assertFalse(VoteRevision.objects.exists())

    def test_denies_unverified_company_and_inactive_user(self):
        self.verify()
        Company.objects.filter(pk=self.company1.pk).update(vote_enabled=False)
        with self.assertRaises(VoteDenied):
            self.cast()
        Company.objects.filter(pk=self.company1.pk).update(vote_enabled=True)
        self.user.is_active = False
        with self.assertRaises(VoteDenied):
            self.cast()
        self.assertFalse(VoteRevision.objects.exists())
