"""Closed internal 6+6 vote service. There is intentionally NO public voting URL.

Only a real external identity provider integration may populate the verified
identity binding. Two independent env gates are OFF by default. Legacy 5-axis
votes are never eligible for the 6+6 scoring contract.
"""
import os
import re

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.core.exceptions import ValidationError
from django.utils import timezone

from companies.models import Company
from criteria_v2.registry import axes_for
from experiences.job_families_v211 import FAMILY_KEYS
from .models import ActiveVote, IdentityVerification, VoteRevision
from .services import VoteDenied, after_three_calendar_months


SIX_VERSION = 'six_v213'
_KEY_PATTERN = re.compile(r'[A-Za-z0-9._:-]{16,100}\Z')
_DIGEST_PATTERN = re.compile(r'[0-9a-f]{64}\Z')
_DEMO_PROVIDERS = {'test-only', 'test', 'stub', 'mock', 'fixture', 'manual', 'demo'}


def six_voting_enabled():
    """Write gate alone is insufficient: a real provider must be configured."""
    trusted = trusted_identity_providers()
    return (os.environ.get('JOBIEW_SIX_VOTING_WRITE_ENABLED') == '1'
            and os.environ.get('JOBIEW_IDENTITY_VOTE_PROVIDER_ENABLED') == '1'
            and bool(trusted))


def trusted_identity_providers():
    candidates = os.environ.get('JOBIEW_IDENTITY_TRUSTED_PROVIDERS', '')
    return {name.strip() for name in candidates.split(',')
            if name.strip() and name.strip().lower() not in _DEMO_PROVIDERS}


def validate_six_scores(source_kind, scores, family=None):
    """Exactly six official keys; null is an abstention, never numeric zero."""
    if source_kind not in ('work', 'interview'):
        raise VoteDenied('Unsupported six-axis vote type')
    expected = {axis.key for axis in axes_for(source_kind)}
    if not isinstance(scores, dict) or set(scores) != expected:
        raise VoteDenied('Exactly six official dimensions are required')
    if any(value is not None and
           (type(value) is not int or not 1 <= value <= 10)
           for value in scores.values()):
        raise VoteDenied('Each score must be an integer 1..10 or null')
    if not any(value is not None for value in scores.values()):
        raise VoteDenied('At least one dimension must be scored')
    if family is not None and (source_kind != 'work' or family not in FAMILY_KEYS):
        raise VoteDenied('Unknown or cross-kind job-family selector')
    return dict(scores)


def _trusted_identity(user, now):
    record = IdentityVerification.objects.select_for_update().filter(user=user).first()
    if (record is None or record.status != 'verified'
            or record.provider not in trusted_identity_providers()
            or record.checked_at is None or record.checked_at > now
            or not isinstance(record.subject_digest, str)
            or not _DIGEST_PATTERN.fullmatch(record.subject_digest)):
        raise VoteDenied('Real independent identity verification required')
    return record


@transaction.atomic
def cast_six_vote(*, user, company_id, source_kind, scores,
                  idempotency_key, job_family=None):
    """Append a new immutable vote, update one active-company pointer.

    PostgreSQL user-row lock serializes concurrent submissions from the same
    account. Identity binding's DB unique digest additionally prevents two
    accounts from carrying the same trusted provider subject.
    """
    if not six_voting_enabled():
        raise VoteDenied('Verified six-axis voting is not available')
    if (not getattr(user, 'is_authenticated', False)
            or user.pk is None or not user.is_active):
        raise VoteDenied('Active authenticated user required')
    if not isinstance(idempotency_key, str) or not _KEY_PATTERN.fullmatch(idempotency_key):
        raise VoteDenied('Invalid idempotency key')
    valid_scores = validate_six_scores(source_kind, scores, family=job_family)
    User = get_user_model()
    # Lock first, before checking replay, cooldown or inserting a revision.
    user = User._default_manager.select_for_update().filter(pk=user.pk).first()
    if user is None or not user.is_active:
        raise VoteDenied('Account is inactive')
    now = timezone.now()
    _trusted_identity(user, now)
    previous = VoteRevision.objects.filter(idempotency_key=idempotency_key).first()
    if previous:
        if (previous.user_id != user.pk or previous.company_id != company_id
                or previous.criteria_version != SIX_VERSION
                or previous.source_kind != source_kind
                or previous.job_family != (job_family or '')
                or previous.scores != valid_scores):
            raise VoteDenied('Idempotency conflict')
        return previous, True
    try:
        company = Company.objects.select_for_update().get(pk=company_id)
    except Company.DoesNotExist:
        raise VoteDenied('Voting not available for the selected company') from None
    if (not company.vote_enabled or company.identity_status != 'verified'
            or company.tech_status != 'verified'):
        raise VoteDenied('Company is not eligible for voting')
    active = (ActiveVote.objects.select_for_update()
              .select_related('revision').filter(user=user).first())
    if active and active.revision.user_id != user.pk:
        raise VoteDenied('Invalid active vote state')
    if active and now < after_three_calendar_months(active.revision.issued_at):
        raise VoteDenied('Voting change locked for three calendar months')
    try:
        # Different users lock different rows. Their globally unique request
        # keys can still race. A savepoint rolls back both writes and avoids
        # exposing SQL/constraint details or leaving an orphan revision.
        with transaction.atomic():
            revision = VoteRevision.objects.create(
                user=user, company=company, scores=valid_scores,
                criteria_version=SIX_VERSION, source_kind=source_kind,
                job_family=job_family or '', issued_at=now,
                idempotency_key=idempotency_key,
            )
            if active is None:
                ActiveVote.objects.create(user=user, revision=revision)
            else:
                active.revision = revision
                active.save(update_fields=['revision'])
    except (IntegrityError, ValidationError):
        raise VoteDenied('Vote could not be accepted') from None
    return revision, False
