"""Preserve source provenance; source scores are NEVER target AI dimension scores."""
from django.conf import settings
from django.db import models


class PublicExperience(models.Model):
    KIND = [('work','تجربه کاری'), ('interview','تجربه مصاحبه')]
    company = models.ForeignKey('companies.Company', on_delete=models.PROTECT, related_name='experiences')
    source_url = models.URLField(max_length=1500, unique=True)
    source_site = models.CharField(max_length=100, default='tajrobewiki.com')
    source_kind = models.CharField(max_length=20, choices=KIND)
    title = models.TextField()
    job_title = models.CharField(max_length=350, blank=True)
    body = models.TextField(blank=True)  # private working copy, not displayed publicly
    pros = models.JSONField(default=list)
    cons = models.JSONField(default=list)
    published_jalali = models.CharField(max_length=100, blank=True)
    employment_period_jalali = models.CharField(max_length=200, blank=True)
    source_rating_5 = models.FloatField(null=True, blank=True)
    source_dimension_ratings = models.JSONField(default=dict)
    content_sha256 = models.CharField(max_length=64)
    crawled_at_utc = models.DateTimeField(null=True, blank=True)
    copyright_review = models.CharField(max_length=24, default='pending')
    company_attribution_status = models.CharField(max_length=24, default='unverified')
    independence_status = models.CharField(max_length=24, default='unknown')
    published_publicly = models.BooleanField(default=False)
    imported_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=['company','source_kind']), models.Index(fields=['content_sha256'])]

    def __str__(self):
        return f'{self.company_id}: {self.title[:70]}'


class ExperienceReviewEvent(models.Model):
    """Append-only staff decisions; NEVER automatically set published_publicly."""
    REVIEW_FIELDS = [
        ('copyright', 'مجوز استفاده و انتشار'),
        ('attribution', 'انتساب به شرکت'),
        ('independence', 'استقلال و تکراری‌بودن تجربه'),
    ]
    DECISIONS = [
        ('pending', 'در انتظار'),
        ('approved', 'مجاز (صرفاً برای این مرحله بررسی)'),
        ('blocked', 'غیرمجاز'),
        ('unverified', 'نیازمند تأیید'),
        ('verified', 'تأیید شده'),
        ('rejected', 'رد شده'),
        ('unknown', 'نامشخص'),
        ('duplicate', 'تکراری'),
    ]
    ALLOWED = {
        'copyright': {'pending', 'approved', 'blocked'},
        'attribution': {'unverified', 'verified', 'rejected'},
        'independence': {'unknown', 'verified', 'duplicate'},
    }
    experience = models.ForeignKey(PublicExperience, on_delete=models.PROTECT, related_name='review_events')
    review_field = models.CharField(max_length=16, choices=REVIEW_FIELDS)
    decision = models.CharField(max_length=24, choices=DECISIONS)
    evidence_url = models.URLField(max_length=1500, blank=True)
    rationale = models.TextField()
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='experience_review_events')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-pk']

    def clean(self):
        from django.core.exceptions import ValidationError
        errors = {}
        if self.pk:
            errors['review_field'] = 'Experience review events are append-only.'
        if self.decision not in self.ALLOWED.get(self.review_field, set()):
            errors['decision'] = 'Decision is not valid for the selected review field.'
        if self.decision in {'approved', 'verified'} and not self.evidence_url.strip():
            errors['evidence_url'] = 'Positive review requires a source URL.'
        if len(self.rationale.strip()) < 10:
            errors['rationale'] = 'Add an explanatory note (at least 10 characters).'
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        from django.db import transaction
        if self.pk is not None:
            raise ValueError('Experience review events are append-only')
        self.full_clean()
        column = {'copyright': 'copyright_review', 'attribution': 'company_attribution_status',
                  'independence': 'independence_status'}[self.review_field]
        with transaction.atomic():
            super().save(*args, **kwargs)
            PublicExperience.objects.filter(pk=self.experience_id).update(**{column: self.decision})

    def delete(self, *args, **kwargs):
        raise ValueError('Experience review events are append-only')

    def __str__(self):
        return f'{self.experience_id}: {self.review_field} → {self.decision}'


class ExperienceJobFamilyEvent(models.Model):
    """Append-only, reviewed work-family assignment pinned to the source and title.

    This decision is about scope selection, not rights, source attribution,
    score approval or a company release. A title/source change makes it stale.
    """
    from .job_families_v211 import FAMILY_CHOICES, JOB_FAMILY_VERSION

    experience = models.ForeignKey(
        PublicExperience, on_delete=models.PROTECT, related_name='job_family_events')
    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='job_family_review_events')
    version = models.CharField(max_length=24, default=JOB_FAMILY_VERSION, editable=False)
    family = models.CharField(max_length=40, choices=FAMILY_CHOICES)
    source_content_sha256 = models.CharField(max_length=64, editable=False)
    job_title_sha256 = models.CharField(max_length=64, editable=False)
    reason = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('-created_at', '-pk')
        indexes = [models.Index(fields=['experience', '-created_at'], name='wi_job_family_exp_ts')]

    def clean(self):
        from django.core.exceptions import ValidationError
        from .job_families_v211 import FAMILY_KEYS, JOB_FAMILY_VERSION, job_title_digest
        errors = {}
        if self.pk is not None:
            errors['family'] = 'Job-family decisions are append-only; record a new decision.'
        if not self.experience_id:
            errors['experience'] = 'An existing work experience is required.'
        else:
            exp = self.experience
            if exp.source_kind != 'work':
                errors['experience'] = 'Interview experiences cannot be assigned work families.'
            if self.source_content_sha256 != exp.content_sha256:
                errors['source_content_sha256'] = 'Source content changed; refresh this decision.'
            if self.job_title_sha256 != job_title_digest(exp.job_title):
                errors['job_title_sha256'] = 'Job title changed; refresh this decision.'
        if self.version != JOB_FAMILY_VERSION:
            errors['version'] = 'Unsupported taxonomy version.'
        if self.family not in FAMILY_KEYS | {'unknown'}:
            errors['family'] = 'Unknown job-family key.'
        if len((self.reason or '').strip()) < 12:
            errors['reason'] = 'Explain the human determination in at least 12 characters.'
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        from django.db import transaction
        if self.pk is not None:
            raise ValueError('Job-family events are append-only.')
        with transaction.atomic():
            current = PublicExperience.objects.select_for_update().get(pk=self.experience_id)
            self.experience = current  # Revalidate against the locked current source/title.
            self.full_clean()
            return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError('Job-family events are append-only.')
