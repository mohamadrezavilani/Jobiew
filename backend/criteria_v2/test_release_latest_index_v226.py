"""The indexed lookup must pick the latest decision, including revocation."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from unittest.mock import patch

from companies.models import Company
from companies.discovery_v211 import _published_candidates
from criteria_v2.models import CriteriaCompanyReleaseEvent


class LatestCompanyReleaseIndexV226Tests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.reviewer = get_user_model().objects.create_user(
            username='latest-release-index-v226', password='synthetic-only')
        cls.company = Company.objects.create(
            id='index-v226-a', display_name='شرکت آزمایشی تصمیم آخر',
            source_name='test', source_url='https://example.test/v226',
        )
        cls.other = Company.objects.create(
            id='index-v226-b', display_name='شرکت دوم',
            source_name='test', source_url='https://example.test/v226other',
        )

    def event(self, company, decision):
        return CriteriaCompanyReleaseEvent.objects.create(
            company=company, reviewer=self.reviewer, decision=decision,
            approved_runs={'1': 'a'*64} if decision == 'published' else {},
            note='دلیل ثبت تصمیم آزمایشی برای بررسی اولویت توقف انتشار.',
        )

    def test_composite_index_matches_exact_lookup_order(self):
        names = {index.name: index.fields
                 for index in CriteriaCompanyReleaseEvent._meta.indexes}
        self.assertEqual(names['wi_release_company_latest'],
                         ['company', '-created_at', '-id'])

    def test_held_latest_excludes_company_even_with_previous_publication(self):
        first = self.event(self.company, 'published')
        second = self.event(self.company, 'held')
        self.event(self.other, 'published')
        with patch('companies.discovery_v211.release_flags_enabled', return_value=True):
            candidates = _published_candidates(Company.objects.all())
            self.assertEqual(set(candidates.values_list('pk', flat=True)),
                             {self.other.pk})
        self.assertEqual(CriteriaCompanyReleaseEvent.objects.filter(
            company=self.company).first().pk, second.pk)
        self.assertNotEqual(first.pk, second.pk)

    def test_equal_timestamps_still_select_newest_primary_key_hold(self):
        release = self.event(self.company, 'published')
        hold = self.event(self.company, 'held')
        shared_time = timezone.now() - timedelta(days=2)
        CriteriaCompanyReleaseEvent.objects.filter(
            pk__in=[release.pk, hold.pk]).update(created_at=shared_time)
        with patch('companies.discovery_v211.release_flags_enabled', return_value=True):
            selected = _published_candidates(
                Company.objects.filter(pk=self.company.pk))
            self.assertFalse(selected.exists())
        self.assertEqual(
            CriteriaCompanyReleaseEvent.objects.filter(
                company=self.company).first().pk, hold.pk)
