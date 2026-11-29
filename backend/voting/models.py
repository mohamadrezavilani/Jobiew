"""Votes are separate from AI evidence. Public voting is disabled until real identity integration."""
from django.conf import settings
from django.db import models

class IdentityVerification(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='workplace_identity')
    status = models.CharField(max_length=20, choices=[('pending','در انتظار'),('verified','تأیید شده'),('rejected','رد شده')],default='pending')
    provider = models.CharField(max_length=40, blank=True)  # No national IDs, phone numbers or raw Shahkar responses
    checked_at = models.DateTimeField(null=True, blank=True)
    # A keyed, irreversible provider-subject digest; never store a national ID or phone.
    subject_digest = models.CharField(max_length=64, unique=True, null=True, blank=True)

class VoteRevision(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='workplace_vote_history')
    company = models.ForeignKey('companies.Company', on_delete=models.PROTECT)
    scores = models.JSONField()
    # Empty fields mark legacy suspended vote records; only six_v213 is eligible
    # for any future public user aggregation.
    criteria_version = models.CharField(max_length=24, blank=True, default='')
    source_kind = models.CharField(max_length=16, blank=True, default='')
    job_family = models.CharField(max_length=40, blank=True, default='')
    issued_at = models.DateTimeField()
    idempotency_key = models.CharField(max_length=100, unique=True)

    class Meta:
        indexes = [models.Index(fields=['company','issued_at'])]

    def clean(self):
        super().clean()
        from django.core.exceptions import ValidationError
        from criteria_v2.registry import axes_for
        from experiences.job_families_v211 import FAMILY_KEYS

        if self.criteria_version != 'six_v213':
            # Never silently promote suspended five-axis history to six-axis data.
            return
        errors = {}
        if self.source_kind not in ('work', 'interview'):
            errors['source_kind'] = 'A six-axis vote requires a valid experience type.'
        else:
            expected = {axis.key for axis in axes_for(self.source_kind)}
            if not isinstance(self.scores, dict) or set(self.scores) != expected:
                errors['scores'] = 'Exactly the six corresponding axes must be present.'
            elif not any(type(score) is int and 1 <= score <= 10
                         for score in self.scores.values()):
                errors['scores'] = 'At least one axis must carry a real numeric vote.'
            elif any(score is not None and
                     (type(score) is not int or not 1 <= score <= 10)
                     for score in self.scores.values()):
                errors['scores'] = 'An axis score is null or an integer 1..10.'
        if self.source_kind == 'work':
            if self.job_family and self.job_family not in FAMILY_KEYS:
                errors['job_family'] = 'Unrecognized work family.'
        elif self.job_family:
            errors['job_family'] = 'Interview votes cannot specify a work family.'
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise ValueError('VoteRevision is append-only')
        if self.criteria_version == 'six_v213':
            self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError('VoteRevision is append-only')

class ActiveVote(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,primary_key=True)
    revision = models.OneToOneField(VoteRevision,on_delete=models.PROTECT)

    def clean(self):
        """The active pointer must belong to the same user, not another account.

        Even superusers/programmatic callers must never attach a verified
        account's active pointer to another person's revision.
        """
        super().clean()
        from django.core.exceptions import ValidationError

        if not self.user_id or not self.revision_id:
            return
        if not VoteRevision.objects.filter(
                pk=self.revision_id, user_id=self.user_id).exists():
            raise ValidationError({
                'revision': 'An active vote must point to a revision from the same user.'
            })

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)
