"""Additive, immutable review/score history; v1 ratings remain untouched.

Phase one only creates the structure and classification queue. No AI/API calls,
no backfill of numeric values, and no migration of historical five-axis scores.
"""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from .registry import AXES, VERSIONS, axes_for, version_for

KIND_CHOICES = [('work', 'شرایط کاری'), ('interview', 'شرایط مصاحبه')]
VERSION_CHOICES = [('work6_v2', 'شش معیار شرایط کاری'), ('interview6_v2', 'شش معیار شرایط مصاحبه')]
AXIS_CHOICES = [(a.key, a.label) for group in AXES.values() for a in group]


class CriteriaReviewEvent(models.Model):
    """Human review of a comment's CLASSIFICATION only, not of its AI scores.

    Absence of a current confirmed event means re-review is still required.
    Even a previous confirmation becomes stale after source content changes.
    """
    DECISIONS = [
        ('confirmed', 'دسته‌بندی تأیید شد؛ آمادهٔ مرحلهٔ ارزیابی'),
        ('needs_revision', 'دسته‌بندی نیازمند اصلاح است'),
        ('excluded', 'این روایت نباید برای معیارها استفاده شود'),
    ]
    experience = models.ForeignKey('experiences.PublicExperience', on_delete=models.PROTECT, related_name='dual_criteria_review_events')
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    source_kind = models.CharField(max_length=20, choices=KIND_CHOICES)
    criteria_version = models.CharField(max_length=16, choices=VERSION_CHOICES)
    source_content_sha256 = models.CharField(max_length=64)
    decision = models.CharField(max_length=20, choices=DECISIONS)
    suggested_kind = models.CharField(max_length=20, choices=KIND_CHOICES, blank=True)
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('-created_at', '-pk')
        indexes = [models.Index(fields=['experience', '-created_at'], name='wi_dual_review_exp_ts')]

    def clean(self):
        super().clean()
        if not self.experience_id:
            raise ValidationError('Source experience is required')
        exp = self.experience
        if exp.source_kind not in VERSIONS or self.source_kind != exp.source_kind:
            raise ValidationError('Stored source_kind does not match the experience')
        if self.criteria_version != version_for(exp.source_kind):
            raise ValidationError('Criteria version does not match experience type')
        if len(exp.content_sha256 or '') != 64 or self.source_content_sha256 != exp.content_sha256:
            raise ValidationError('Review refers to stale source content')
        if self.decision != 'confirmed' and len(self.note.strip()) < 8:
            raise ValidationError('Explain why the comment needs revision/exclusion')
        if self.decision == 'confirmed' and self.suggested_kind:
            raise ValidationError('A confirmed type cannot have a different proposed type')
        if self.suggested_kind and self.suggested_kind == exp.source_kind:
            raise ValidationError('Suggested new kind must differ from existing kind')

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise ValueError('Review history is append-only')
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError('Review history is append-only')


class CriteriaAnalysis(models.Model):
    """Future new-version scoring runs, isolated from legacy AiAssessment rows.

    No existing data is migrated or recalculated when this table is created.
    Publication of these results is NOT implemented in the architecture phase.
    """
    experience = models.ForeignKey('experiences.PublicExperience', on_delete=models.PROTECT, related_name='dual_criteria_analyses')
    criteria_version = models.CharField(max_length=16, choices=VERSION_CHOICES)
    source_content_sha256 = models.CharField(max_length=64)
    model_name = models.CharField(max_length=120)
    prompt_version = models.CharField(max_length=120)
    run_id = models.CharField(max_length=120, unique=True)
    raw_payload = models.JSONField(default=dict, blank=True)
    review_status = models.CharField(max_length=24, default='unreviewed')
    created_at = models.DateTimeField(auto_now_add=True)

    def clean(self):
        super().clean()
        if not self.experience_id:
            return
        if self.criteria_version != version_for(self.experience.source_kind):
            raise ValidationError('Cross-kind or outdated criteria version')
        if self.source_content_sha256 != self.experience.content_sha256:
            raise ValidationError('Assessment must match current source hash')

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


class CriteriaAxisScore(models.Model):
    """Six-axis results reserved for the next phase: NULL is no score, not zero."""
    analysis = models.ForeignKey(CriteriaAnalysis, on_delete=models.PROTECT, related_name='axis_scores')
    key = models.CharField(max_length=60, choices=AXIS_CHOICES)
    score = models.PositiveSmallIntegerField(null=True, blank=True)
    confidence = models.PositiveSmallIntegerField(default=0)
    evidence = models.JSONField(default=list, blank=True)
    explanation = models.TextField(blank=True)
    semantic_status = models.CharField(max_length=24, default='unreviewed')

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['analysis', 'key'], name='wi_dual_score_one_key_per_run'),
            models.CheckConstraint(condition=Q(score__isnull=True) | (Q(score__gte=1) & Q(score__lte=10)), name='wi_dual_score_range_1_10'),
            models.CheckConstraint(condition=Q(confidence__gte=0) & Q(confidence__lte=100), name='wi_dual_confidence_range_100'),
        ]

    def clean(self):
        super().clean()
        if not self.analysis_id:
            return
        valid_keys = {a.key for a in axes_for(self.analysis.experience.source_kind)}
        if self.key not in valid_keys:
            raise ValidationError('Cannot attach an interview axis to a work analysis, or vice versa')
        if self.score is None and self.confidence:
            raise ValidationError('Abstention requires zero confidence')
        if self.score is not None and not self.evidence:
            raise ValidationError('A numerical score requires source evidence')

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

class CriteriaScoreReviewEvent(models.Model):
    """Append-only human score review; neither edits the source nor publishes ratings."""
    analysis = models.ForeignKey(CriteriaAnalysis, on_delete=models.PROTECT,
                                 related_name='human_score_review_events')
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    source_content_sha256 = models.CharField(max_length=64)
    decisions = models.JSONField(default=dict)
    note = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('-created_at', '-pk')
        constraints = [models.UniqueConstraint(fields=['analysis'], name='wi_dual_one_human_review')]

    def clean(self):
        super().clean()
        if not self.analysis_id:
            raise ValidationError('Analysis is required')
        if self.source_content_sha256 != self.analysis.source_content_sha256:
            raise ValidationError('Review has a stale source content hash')
        if not isinstance(self.decisions, dict) or set(self.decisions) != {
                a.key for a in axes_for(self.analysis.experience.source_kind)}:
            raise ValidationError('All six independent axes require a decision')
        if any(x not in {'approve', 'reject', 'abstain'} for x in self.decisions.values()):
            raise ValidationError('Invalid score review decision')
        if not 12 <= len((self.note or '').strip()) <= 1500:
            raise ValidationError('Human review note must be 12..1500 characters')

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise ValueError('Score review events are append-only')
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError('Score review events are append-only')


class CheckpointApprovalReceipt(models.Model):
    """Immutable human six-axis snapshot; not a rights or publication approval."""
    analysis = models.OneToOneField(
        CriteriaAnalysis, on_delete=models.PROTECT, related_name='checkpoint_approval_receipt')
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    score_review_event = models.OneToOneField(
        CriteriaScoreReviewEvent, on_delete=models.PROTECT)
    source_content_sha256 = models.CharField(max_length=64)
    scores_sha256 = models.CharField(max_length=64)
    batch_token = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise ValueError('Approval receipt is append-only')
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError('Approval receipts are append-only')


class CriteriaCompanyReleaseEvent(models.Model):
    """Append-only owner decision to publish a fixed, reviewed company score set.

    Every public read rechecks its score digest and the source rights; a new
    private import or later approval is never published by an older event.
    """
    DECISIONS = [('published', 'انتشار امتیازهای تأییدشده'),
                 ('held', 'توقف انتشار امتیازهای شرکت')]
    company = models.ForeignKey('companies.Company', on_delete=models.PROTECT,
                                related_name='dual_score_release_events')
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    decision = models.CharField(max_length=16, choices=DECISIONS)
    approved_runs = models.JSONField(default=dict, blank=True)
    note = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('-created_at', '-pk')
        # Every public card and advanced filter reads the latest decision,
        # including a newer HOLD. A partial 'published-only' index would be
        # incorrect because it could resurrect a superseded release.
        indexes = [
            models.Index(fields=['company', '-created_at', '-id'],
                         name='wi_release_company_latest'),
        ]

    def clean(self):
        super().clean()
        import re
        errors = {}
        if self.pk is not None:
            errors['decision'] = 'Company release audit is append-only.'
        if self.decision not in ('published', 'held'):
            errors['decision'] = 'Unknown release decision.'
        if (not isinstance(self.approved_runs, dict) or len(self.approved_runs) > 1000
                or any(not isinstance(k, str) or not k.isdecimal() or
                       not isinstance(v, str) or
                       re.fullmatch(r'[0-9a-f]{64}', v) is None
                       for k, v in self.approved_runs.items())):
            errors['approved_runs'] = 'Invalid immutable score approvals.'
        if (self.decision == 'held' and self.approved_runs) or (
                self.decision == 'published' and not self.approved_runs):
            errors['approved_runs'] = 'Published decisions need scores; holds are empty.'
        if not 20 <= len((self.note or '').strip()) <= 1200:
            errors['note'] = 'Human publication rationale must be 20..1200 chars.'
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise ValueError('Company releases are append-only')
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError('Company releases are append-only')


class CriteriaClaudeComparison(models.Model):
    """Optional, independent paid Claude second opinion on a private 6-axis run.

    Never modifies checkpoint, human review, publication, rights or source text.
    Only one attempt per analyzed experience: no implicit paid retries.
    """
    STATUS = [
        ('running', 'درحال اجرا'),
        ('completed', 'تکمیل‌شده'),
        ('needs_review', 'نیازمند بررسی نوع تجربه'),
        ('failed', 'ناموفق'),
    ]
    analysis = models.OneToOneField(
        CriteriaAnalysis, on_delete=models.PROTECT,
        related_name='claude_six_comparison')
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    source_content_sha256 = models.CharField(max_length=64)
    story_sha256 = models.CharField(max_length=64)
    model_id = models.CharField(max_length=100)
    status = models.CharField(max_length=24, choices=STATUS, default='running')
    detected_kind = models.CharField(max_length=20, blank=True)
    claude_axes = models.JSONField(default=dict, blank=True)
    comparison = models.JSONField(default=dict, blank=True)
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    error_type = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ('-created_at', '-pk')

    def clean(self):
        super().clean()
        if self.pk:
            raise ValidationError('Claude review audit cannot be edited via forms.')
        if self.analysis_id and self.source_content_sha256 != self.analysis.source_content_sha256:
            raise ValidationError('Claude source hash must match the original checkpoint.')
        if len(self.story_sha256) != 64:
            raise ValidationError('Claude story fingerprint must be recorded.')

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValueError('Claude review audit cannot be manually rewritten.')
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError('Claude review audit is protected.')


class CriteriaPublicScoreSnapshot(models.Model):
    """Immutable capture-time numeric public AI summary, never a private checkpoint.

    Its timestamp is when a released *view* was observed, NOT the experience
    occurrence/publication date. The public API additionally checks the current
    company release and only exposes its own snapshots, so a later hold or
    superseding release cannot leak previously cleared numbers.
    """
    company = models.ForeignKey('companies.Company', on_delete=models.PROTECT,
                                related_name='public_score_snapshots')
    release_event = models.ForeignKey(
        CriteriaCompanyReleaseEvent, on_delete=models.PROTECT,
        related_name='public_score_snapshots')
    source_kind = models.CharField(max_length=16, choices=KIND_CHOICES)
    source = models.CharField(max_length=12, choices=[('ai', 'تحلیل متن‌ها')], default='ai')
    family = models.CharField(max_length=40, blank=True, default='')
    schema_version = models.CharField(max_length=30, default='public_six_snapshot_v1')
    data = models.JSONField()
    fingerprint = models.CharField(max_length=64)
    captured_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('-captured_at', '-pk')
        indexes = [models.Index(fields=['company', 'source_kind', 'family', '-captured_at'],
                                name='wi_pubshot_company_kind_ts')]

    def clean(self):
        import re
        from .registry import axes_for
        from experiences.job_families_v211 import FAMILY_KEYS
        from .public_snapshot_v212 import snapshot_payload_is_valid
        errors = {}
        if self.pk is not None:
            errors['data'] = 'Public snapshots are append-only; create a new record.'
        from .proof_history_v240 import SCHEMA_V2, proof_payload_valid, proof_fingerprint
        if self.schema_version not in ('public_six_snapshot_v1', SCHEMA_V2):
            errors['schema_version'] = 'Unknown snapshot schema.'
        if self.source != 'ai':
            errors['source'] = 'Only released AI summaries can be snapshotted yet.'
        if self.family and (self.source_kind != 'work' or self.family not in FAMILY_KEYS):
            errors['family'] = 'Family-specific snapshots are work-only.'
        if self.release_event_id and (self.release_event.company_id != self.company_id
                                      or self.release_event.decision != 'published'):
            errors['release_event'] = 'Snapshot requires a matching published release.'
        validator = proof_payload_valid if self.schema_version == SCHEMA_V2 else snapshot_payload_is_valid
        if self.source_kind not in ('work', 'interview') or not validator(
                self.data, self.source_kind):
            errors['data'] = 'Snapshot must contain exactly six safe, numeric public axes.'
        if not re.fullmatch(r'[0-9a-f]{64}', self.fingerprint or ''):
            errors['fingerprint'] = 'Immutable snapshot requires a SHA256 digest.'
        elif (self.release_event_id and self.source_kind in ('work', 'interview')
              and isinstance(self.data, dict)):
            from .public_snapshot_v212 import snapshot_fingerprint
            fingerprint = proof_fingerprint if self.schema_version == SCHEMA_V2 else snapshot_fingerprint
            if self.fingerprint != fingerprint(
                    self.release_event_id, self.source_kind, self.family, self.data):
                errors['fingerprint'] = 'Digest must match this released scope exactly.'
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise ValueError('Public snapshots are append-only.')
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError('Public snapshots are append-only.')


class CriteriaDiscoveryIndexState(models.Model):
    """One global version for the *optional, non-public* release-safe read index.

    PostgreSQL statement triggers bump generation on every relevant source,
    human decision, company or release mutation (including raw SQL). A build
    from an older generation can never be consumed. Nothing is authorized by
    the existence of this metadata record.
    """
    singleton = models.PositiveSmallIntegerField(primary_key=True, default=1)
    generation = models.PositiveBigIntegerField(default=0)
    building_generation = models.PositiveBigIntegerField(null=True, blank=True)
    ready_generation = models.PositiveBigIntegerField(null=True, blank=True)
    build_cursor = models.CharField(max_length=24, blank=True, default='')
    config_sha256 = models.CharField(max_length=64, blank=True, default='')


class CriteriaDiscoveryIndexRow(models.Model):
    """Only six numeric public AI dimensions, never source/private evidence.

    A complete generation has exactly one row for every company and each
    supported kind/family scope, even when no score has been released.
    The row is *not* sufficient to display public data unless the PostgreSQL
    global generation and feature flags still match the ready build.
    """
    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE,
        related_name='discovery_index_rows')
    source_kind = models.CharField(max_length=16, choices=KIND_CHOICES)
    family = models.CharField(max_length=40, blank=True, default='')
    release_event = models.ForeignKey(
        CriteriaCompanyReleaseEvent, on_delete=models.PROTECT,
        null=True, blank=True)
    build_generation = models.PositiveBigIntegerField()
    available = models.BooleanField(default=False)
    coverage_count = models.PositiveIntegerField(default=0)
    average = models.DecimalField(max_digits=3, decimal_places=1,
                                  null=True, blank=True)
    full_coverage = models.BooleanField(default=False)
    all_sufficient = models.BooleanField(default=False)
    source = models.JSONField(default=dict)
    score_1 = models.DecimalField(max_digits=3, decimal_places=1,
                                  null=True, blank=True)
    score_2 = models.DecimalField(max_digits=3, decimal_places=1,
                                  null=True, blank=True)
    score_3 = models.DecimalField(max_digits=3, decimal_places=1,
                                  null=True, blank=True)
    score_4 = models.DecimalField(max_digits=3, decimal_places=1,
                                  null=True, blank=True)
    score_5 = models.DecimalField(max_digits=3, decimal_places=1,
                                  null=True, blank=True)
    score_6 = models.DecimalField(max_digits=3, decimal_places=1,
                                  null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['company', 'source_kind', 'family'],
                name='wi_discidx_scope_unique'),
        ]
        indexes = [
            models.Index(
                fields=['source_kind', 'family', 'available', '-average'],
                name='wi_discidx_kind_average'),
            models.Index(
                fields=['source_kind', 'family', '-coverage_count'],
                name='wi_discidx_kind_coverage'),
        ]
