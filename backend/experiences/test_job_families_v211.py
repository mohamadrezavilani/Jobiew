"""Versioned human job-family classification; never infer roles from titles."""
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase, RequestFactory

from companies.models import Company
from experiences.admin import ExperienceJobFamilyEventAdmin
from experiences.job_families_v211 import (
    JOB_FAMILIES, JOB_FAMILY_VERSION, current_family_experience_ids, job_title_digest,
)
from experiences.models import PublicExperience, ExperienceJobFamilyEvent


class JobFamilyAuditV211Tests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            id='family-v211', source_name='archive',
            source_url='https://example.test/company-family', display_name='نمونهٔ آزمون خانواده شغلی',
        )
        cls.staff = get_user_model().objects.create_superuser(
            username='family-v211-staff', email='family-staff@example.test',
            password='test-only-password',
        )
        cls.work = PublicExperience.objects.create(
            company=cls.company, source_url='https://example.test/work-family',
            source_kind='work', title='PRIVATE_WORK_TITLE', job_title='مهندس نرم‌افزار',
            body='PRIVATE_WORK_BODY', content_sha256='a' * 64,
        )
        cls.interview = PublicExperience.objects.create(
            company=cls.company, source_url='https://example.test/interview-family',
            source_kind='interview', title='PRIVATE_INTERVIEW_TITLE',
            job_title='مصاحبه فنی', content_sha256='b' * 64,
        )

    def record(self, exp=None, family='tech_product_data', *, reviewer=None):
        exp = exp or self.work
        return ExperienceJobFamilyEvent.objects.create(
            experience=exp, reviewer=reviewer or self.staff, family=family,
            source_content_sha256=exp.content_sha256,
            job_title_sha256=job_title_digest(exp.job_title),
            reason='بازبین از عنوان و زمینهٔ شغلی مدرک معتبر را بررسی کرده است.',
        )

    def test_all_six_source_design_choices_are_fixed_and_reviewed_only(self):
        self.assertEqual(len(JOB_FAMILIES), 6)
        self.assertEqual(JOB_FAMILY_VERSION, 'job_family_v1')
        self.assertEqual(current_family_experience_ids(self.company, 'tech_product_data'), set())
        self.assertFalse(ExperienceJobFamilyEvent.objects.exists())
        with self.assertRaises(ValueError):
            current_family_experience_ids(self.company, 'unknown')

    def test_work_classification_is_pinned_and_only_in_its_chosen_family(self):
        event = self.record()
        self.assertEqual(event.version, JOB_FAMILY_VERSION)
        self.assertEqual(current_family_experience_ids(self.company, 'tech_product_data'), {self.work.pk})
        self.assertEqual(current_family_experience_ids(self.company, 'customer_support'), set())
        self.assertEqual(PublicExperience.objects.get(pk=self.work.pk).job_title, 'مهندس نرم‌افزار')

    def test_newer_unknown_revokes_previous_decision_without_deleting_event(self):
        self.record()
        self.record(family='unknown')
        self.assertEqual(ExperienceJobFamilyEvent.objects.count(), 2)
        self.assertEqual(current_family_experience_ids(self.company, 'tech_product_data'), set())
        self.record(family='customer_support')
        self.assertEqual(current_family_experience_ids(self.company, 'customer_support'), {self.work.pk})
        self.assertEqual(current_family_experience_ids(self.company, 'tech_product_data'), set())

    def test_change_of_title_or_source_invalidates_historical_assignment(self):
        self.record()
        PublicExperience.objects.filter(pk=self.work.pk).update(job_title='عنوان شغلی تغییر کرده')
        self.assertEqual(current_family_experience_ids(self.company, 'tech_product_data'), set())
        PublicExperience.objects.filter(pk=self.work.pk).update(job_title='مهندس نرم‌افزار')
        self.assertEqual(current_family_experience_ids(self.company, 'tech_product_data'), {self.work.pk})
        PublicExperience.objects.filter(pk=self.work.pk).update(content_sha256='c' * 64)
        self.assertEqual(current_family_experience_ids(self.company, 'tech_product_data'), set())

    def test_classification_never_accepts_interviews_or_bad_taxonomy(self):
        with self.assertRaises(ValidationError):
            self.record(exp=self.interview)
        with self.assertRaises(ValidationError):
            self.record(family='made_up_family')
        with self.assertRaises(ValidationError):
            ExperienceJobFamilyEvent.objects.create(
                experience=self.work, reviewer=self.staff, family='tech_product_data',
                source_content_sha256='d' * 64, job_title_sha256=job_title_digest(self.work.job_title),
                reason='بازبین بررسی مستقل انجام داده است.',
            )
        self.assertFalse(ExperienceJobFamilyEvent.objects.exists())

    def test_history_cannot_be_changed_or_deleted_through_models(self):
        event = self.record()
        event.family = 'sales_marketing'
        with self.assertRaises(ValueError):
            event.save()
        with self.assertRaises(ValueError):
            event.delete()

    def test_admin_one_step_populates_audited_hashes_and_rejects_edit(self):
        site = ExperienceJobFamilyEventAdmin(ExperienceJobFamilyEvent, admin.site)
        request = RequestFactory().post('/admin/experiences/experiencejobfamilyevent/add/')
        request.user = self.staff
        obj = ExperienceJobFamilyEvent(
            experience=self.work, family='tech_product_data',
            reason='بازبین عنوان شغلی را با زمینهٔ متن تطبیق داده است.',
        )
        site.save_model(request, obj, None, change=False)
        self.assertEqual(obj.source_content_sha256, self.work.content_sha256)
        self.assertEqual(obj.job_title_sha256, job_title_digest(self.work.job_title))
        self.assertEqual(obj.reviewer, self.staff)
        self.assertFalse(site.has_change_permission(request, obj))
        self.assertFalse(site.has_delete_permission(request, obj))
        self.assertEqual(current_family_experience_ids(self.company, 'tech_product_data'), {self.work.pk})

    def test_real_admin_add_form_completes_without_manual_sha_fields(self):
        """End-to-end admin POST, not merely a direct save_model() call."""
        from django.urls import reverse
        self.client.force_login(self.staff)
        url = reverse('admin:experiences_experiencejobfamilyevent_add')
        payload = {
            'experience': str(self.work.pk),
            'family': 'tech_product_data',
            'reason': 'بازبین از عنوان و زمینهٔ واقعی تجربه، دسته‌بندی را تأیید کرده است.',
            '_save': 'ذخیره',
        }
        response = self.client.post(url, payload)
        self.assertEqual(response.status_code, 302, response.content.decode('utf8')[:1500])
        event = ExperienceJobFamilyEvent.objects.get()
        self.assertEqual(event.reviewer, self.staff)
        self.assertEqual(event.source_content_sha256, self.work.content_sha256)
        self.assertEqual(event.job_title_sha256, job_title_digest(self.work.job_title))
        self.assertEqual(event.family, 'tech_product_data')

    def test_real_admin_add_form_rejects_interview_without_partial_write(self):
        from django.urls import reverse
        self.client.force_login(self.staff)
        response = self.client.post(
            reverse('admin:experiences_experiencejobfamilyevent_add'),
            {
                'experience': str(self.interview.pk),
                'family': 'tech_product_data',
                'reason': 'بازبین این دسته‌بندی را بررسی کرده اما نوع تجربه مصاحبه است.',
                '_save': 'ذخیره',
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Interview experiences cannot be assigned work families.')
        self.assertFalse(ExperienceJobFamilyEvent.objects.exists())
