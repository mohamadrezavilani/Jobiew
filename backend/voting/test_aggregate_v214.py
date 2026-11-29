"""Current active six-axis votes only. No vote identities or raw data in result."""
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from companies.models import Company
from criteria_v2.registry import axes_for
from voting.aggregate_v214 import aggregate_verified_active_votes
from voting.models import ActiveVote, IdentityVerification, VoteRevision


class ActiveVoteAggregationV214Tests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            id='aggregation-v214', source_name='archive',
            source_url='https://example.test/agg214',
            display_name='شرکت آزمون تجمیع امن',
            identity_status='verified', tech_status='verified', vote_enabled=True,
        )
        cls.other = Company.objects.create(
            id='aggregation-other-214', source_name='archive',
            source_url='https://example.test/agg214-other',
            display_name='شرکت دیگر', identity_status='verified',
            tech_status='verified', vote_enabled=True,
        )
        cls.work_axes = [axis.key for axis in axes_for('work')]
        cls.interview_axes = [axis.key for axis in axes_for('interview')]

    def flags(self):
        return patch.dict('os.environ', {
            'JOBIEW_SIX_VOTING_WRITE_ENABLED':'1',
            'JOBIEW_IDENTITY_VOTE_PROVIDER_ENABLED':'1',
            'JOBIEW_IDENTITY_TRUSTED_PROVIDERS':'real-provider-test-contract',
        })

    def add(self, n, *, company=None, kind='work', value=7,
            family='', status='verified', provider='real-provider-test-contract',
            version='six_v213', identity=True, active=True):
        user = get_user_model().objects.create_user(
            username=f'aggregation-v214-{n}', password='unit-only',
        )
        if identity:
            IdentityVerification.objects.create(
                user=user, status=status, provider=provider,
                checked_at=timezone.now()-timedelta(days=1),
                subject_digest=f'{n + 1:064x}',
            )
        scores = {axis.key:None for axis in axes_for(kind)}
        scores[axes_for(kind)[0].key] = value
        revision = VoteRevision.objects.create(
            user=user, company=company or self.company, scores=scores,
            issued_at=timezone.now(), idempotency_key=f'aggregation-request-{n:08d}',
            criteria_version=version, source_kind=kind, job_family=family,
        )
        if active:
            ActiveVote.objects.create(user=user, revision=revision)
        return user, revision

    def test_default_closed_and_missing_identity_never_enter_results(self):
        self.add(1)
        with patch.dict('os.environ', {
            'JOBIEW_SIX_VOTING_WRITE_ENABLED':'0',
            'JOBIEW_IDENTITY_VOTE_PROVIDER_ENABLED':'0',
            'JOBIEW_IDENTITY_TRUSTED_PROVIDERS':'',
        }):
            result = aggregate_verified_active_votes(self.company, 'work')
        self.assertFalse(result['available'])
        self.assertEqual(result['coverage_count'], 0)
        self.assertIsNone(result['axes'][0]['score'])
        self.assertEqual(result['axes'][0]['distribution'], {
            '1-4':0,'5-7':0,'8-10':0,
        })

    def test_six_active_votes_independent_axis_sufficiency_and_histogram(self):
        for n, value in enumerate((3, 6, 9, 10, 1, 8)):
            self.add(n + 10, value=value)
        with self.flags():
            result = aggregate_verified_active_votes(self.company, 'work')
        self.assertTrue(result['available'])
        self.assertEqual(result['coverage_count'], 6)
        self.assertEqual(result['axes'][0]['count'], 6)
        self.assertEqual(result['axes'][0]['score'], 6.2)
        self.assertEqual(result['axes'][0]['sufficiency'], 'sufficient')
        self.assertEqual(result['axes'][0]['distribution'], {
            '1-4':2,'5-7':1,'8-10':3,
        })
        self.assertEqual(sum(result['axes'][0]['distribution'].values()), 6)
        self.assertEqual(result['axes'][1]['count'], 0)
        self.assertEqual(result['axes'][1]['sufficiency'], 'insufficient')
        self.assertIsNone(result['axes'][1]['score'])
        self.assertFalse(result['full_coverage'])
        self.assertFalse(result['all_sufficient'])
        self.assertNotIn('aggregation-v214-', str(result))
        self.assertNotIn('subject_digest', str(result))
        self.assertNotIn('provider', str(result))

    def test_one_to_five_active_votes_are_partial_and_unknown_is_null(self):
        self.add(33, value=1)
        with self.flags():
            one = aggregate_verified_active_votes(self.company, 'work')
        self.assertEqual(one['axes'][0]['sufficiency'], 'partial')
        self.assertEqual(one['axes'][0]['score'], 1)
        self.assertEqual(one['axes'][1]['score'], None)
        for n in range(34, 38):
            self.add(n, value=9)
        with self.flags():
            five = aggregate_verified_active_votes(self.company, 'work')
        self.assertEqual(five['axes'][0]['count'], 5)
        self.assertEqual(five['axes'][0]['sufficiency'], 'partial')

    def test_legacy_unverified_revoked_other_company_and_old_revision_excluded(self):
        self.add(40, value=9)
        self.add(41, value=5, status='rejected')
        self.add(42, value=6, provider='test-only')
        self.add(43, value=1, version='')
        self.add(44, value=1, company=self.other)
        self.add(45, value=4, identity=False)
        user, old = self.add(46, value=2, active=True)
        current = VoteRevision.objects.create(
            user=user, company=self.other, criteria_version='six_v213',
            source_kind='work', job_family='', issued_at=timezone.now(),
            scores=old.scores, idempotency_key='aggregation-request-046-second',
        )
        ActiveVote.objects.filter(user=user).update(revision=current)
        with self.flags():
            result = aggregate_verified_active_votes(self.company, 'work')
        self.assertEqual(result['coverage_count'], 1)
        self.assertEqual(result['axes'][0]['score'], 9.0)

    def test_work_family_and_interview_remain_separate(self):
        self.add(51, family='tech_product_data', value=9)
        self.add(52, family='customer_support', value=1)
        self.add(53, kind='interview', value=10)
        with self.flags():
            work = aggregate_verified_active_votes(self.company, 'work')
            tech = aggregate_verified_active_votes(
                self.company, 'work', family='tech_product_data')
            support = aggregate_verified_active_votes(
                self.company, 'work', family='customer_support')
            interview = aggregate_verified_active_votes(self.company, 'interview')
        self.assertEqual(work['coverage_count'], 2)
        self.assertEqual(work['axes'][0]['score'], 5)
        self.assertEqual(tech['coverage_count'], 1)
        self.assertEqual(tech['axes'][0]['score'], 9)
        self.assertEqual(support['axes'][0]['score'], 1)
        self.assertEqual(interview['coverage_count'], 1)
        self.assertEqual(interview['axes'][0]['score'], 10)
        self.assertEqual(interview['axes'][0]['key'], self.interview_axes[0])
        self.assertNotEqual(interview['axes'][0]['key'], self.work_axes[0])
        with self.assertRaises(ValueError):
            aggregate_verified_active_votes(self.company,'interview',
                                             family='tech_product_data')

    def test_identity_revocation_and_company_voting_hold_are_live(self):
        user, _ = self.add(60, value=8)
        with self.flags():
            before = aggregate_verified_active_votes(self.company, 'work')
            IdentityVerification.objects.filter(user=user).update(status='rejected')
            after = aggregate_verified_active_votes(self.company, 'work')
            Company.objects.filter(pk=self.company.pk).update(vote_enabled=False)
            self.company.refresh_from_db()
            disabled = aggregate_verified_active_votes(self.company, 'work')
        self.assertEqual(before['coverage_count'], 1)
        self.assertEqual(after['coverage_count'], 0)
        self.assertEqual(disabled['coverage_count'], 0)
