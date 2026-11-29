"""Manual batch capture: scoped, bounded, read-only by default, safely resumable."""
import io
import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from companies.models import Company
from criteria_v2.models import CriteriaCompanyReleaseEvent, CriteriaPublicScoreSnapshot
from criteria_v2.management.commands.capture_public_snapshot_batch_v221 import (
    select_candidate_batch,
)


class RealReleaseBatchCaptureV221Tests(TestCase):
    @classmethod
    def setUpTestData(cls):
        reviewer = get_user_model().objects.create_user(
            username='batch-capture-v221-reviewer', password='unit-tests-only')
        cls.companies = []
        for n in range(3):
            company = Company.objects.create(
                id=f'batch-v221-{n:02d}', display_name=f'PRIVATE_COMPANY_{n}',
                source_name='test', source_url=f'https://example.test/batch-v221/{n}')
            cls.companies.append(company)
            CriteriaCompanyReleaseEvent.objects.create(
                company=company, reviewer=reviewer,
                decision='published', approved_runs={str(n + 1): 'a' * 64},
                note='صرفاً تصمیم آزمایشی انتشار جهت آزمودن منطق اجرای batch.',
            )
        CriteriaCompanyReleaseEvent.objects.create(
            company=cls.companies[2], reviewer=reviewer,
            decision='held', approved_runs={},
            note='توقف انتشار این داده‌ها صرفاً برای بررسی آزمون حفظ حریم خصوصی.',
        )

    def output(self, **options):
        out = io.StringIO()
        call_command('capture_public_snapshot_batch_v221', stdout=out, **options)
        return json.loads(out.getvalue())

    def fake_capture(self, company, *, kind='work', family=None, apply=False):
        return {
            'reason': 'captured_now' if apply else 'dry_run_would_insert',
            'created': apply, 'eligible': True,
        }

    def test_batch_uses_latest_release_and_exact_cursor_before_second_page(self):
        first, cursor = select_candidate_batch(limit=1)
        self.assertEqual([x.pk for x in first], [self.companies[0].pk])
        self.assertEqual(cursor, self.companies[0].pk)
        second, next_cursor = select_candidate_batch(after_id=cursor, limit=1)
        self.assertEqual([x.pk for x in second], [self.companies[1].pk])
        self.assertIsNone(next_cursor)
        self.assertNotIn(self.companies[2].pk, [x.pk for x in first + second])

    def test_default_dry_run_does_not_write_and_does_not_expose_company_or_story(self):
        with patch(
            'criteria_v2.management.commands.capture_public_snapshot_batch_v221.capture_current_ai_snapshot',
            side_effect=self.fake_capture,
        ) as service:
            report = self.output(kind='both', limit=1)
        self.assertEqual(report['mode'], 'DRY_RUN_READ_ONLY')
        self.assertEqual(report['company_candidates_scanned'], 1)
        self.assertEqual(report['scope_checks'], 2)
        self.assertEqual(report['would_insert'], 2)
        self.assertEqual(report['inserted'], 0)
        self.assertTrue(report['has_more_candidates'])
        self.assertEqual(report['next_after_id'], self.companies[0].pk)
        self.assertEqual([c.kwargs['apply'] for c in service.call_args_list], [False, False])
        for forbidden in ('PRIVATE_COMPANY_', 'PRIVATE_BODY', 'subject_digest', 'idempotency_key'):
            self.assertNotIn(forbidden, str(report))
        self.assertEqual(CriteriaPublicScoreSnapshot.objects.count(), 0)
        self.assertFalse(report['public_history_api_enabled'])
        self.assertFalse(report['historical_backfill'])

    def test_disabled_write_flag_and_missing_acknowledgement_prevent_service_call(self):
        with patch(
            'criteria_v2.management.commands.capture_public_snapshot_batch_v221.capture_current_ai_snapshot',
        ) as service:
            with self.assertRaises(CommandError):
                self.output(apply=True, kind='work')
            with patch.dict('os.environ', {'JOBIEW_PUBLIC_SNAPSHOT_BATCH_CAPTURE_ENABLED':'0'}):
                with self.assertRaises(CommandError):
                    self.output(apply=True, acknowledge_real_capture=True, kind='work')
        service.assert_not_called()
        self.assertEqual(CriteriaPublicScoreSnapshot.objects.count(), 0)

    def test_opted_in_capture_calls_existing_locked_release_gate_not_new_engine(self):
        with patch.dict('os.environ', {'JOBIEW_PUBLIC_SNAPSHOT_BATCH_CAPTURE_ENABLED':'1'}), patch(
            'criteria_v2.management.commands.capture_public_snapshot_batch_v221.capture_current_ai_snapshot',
            side_effect=self.fake_capture,
        ) as service:
            report = self.output(
                apply=True, acknowledge_real_capture=True,
                kind='work', family='tech_product_data', limit=2)
        self.assertEqual(report['mode'], 'APPLY')
        self.assertEqual(report['inserted'], 2)
        self.assertEqual(report['scope_checks'], 2)
        self.assertEqual(report['family_scope'], 'tech_product_data')
        self.assertFalse(report['has_more_candidates'])
        self.assertTrue(all(c.kwargs['family'] == 'tech_product_data'
                            for c in service.call_args_list))
        self.assertTrue(all(c.kwargs['apply'] for c in service.call_args_list))
        # This test patches the service, so no database state changes.
        self.assertEqual(CriteriaPublicScoreSnapshot.objects.count(), 0)

    def test_invalid_batch_limit_cursor_and_cross_kind_family_fail_closed(self):
        for value in (-1, 0, 11, 2500):
            with self.subTest(limit=value), self.assertRaises(CommandError):
                self.output(limit=value)
        for cursor in ('bad\ntext', 'a'*25):
            with self.subTest(cursor=cursor), self.assertRaises(CommandError):
                self.output(after_id=cursor)
        for kind in ('interview', 'both'):
            with self.subTest(kind=kind), self.assertRaises(CommandError):
                self.output(kind=kind, family='tech_product_data')
        with self.assertRaises(CommandError):
            self.output(kind='work', family='made_up_family')

    def test_without_release_proofs_real_service_never_creates_snapshots(self):
        # All company release events here are synthetically 'published' with
        # non-real run hashes. Real publication/rights checks must reject them.
        with patch.dict('os.environ', {
            'JOBIEW_DUAL6_PUBLICATION_ENABLED':'0',
            'JOBIEW_GPT6_APPROVED_PUBLICATION_ENABLED':'0',
        }):
            report = self.output(limit=2, kind='work')
        self.assertEqual(report['ineligible_or_unpublished'], 2)
        self.assertEqual(report['inserted'], 0)
        self.assertEqual(report['would_insert'], 0)
        self.assertEqual(CriteriaPublicScoreSnapshot.objects.count(), 0)
