"""Closed adapter-facing identity lifecycle; no route or provider integration.

Only a future authenticated, signature-validated provider adapter may call
bind_verified_subject after validating issuer, audience, nonce/replay, session
ownership, canonical subject and consent. This module does NOT do that work,
and must never receive unverified browser data. No public caller exists.
"""
import os
from datetime import datetime, timedelta

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.utils import timezone

from .identity_digest_v219 import IdentityBindingUnavailable, fingerprint_verified_person
from .models import IdentityVerification
from .six_votes_v213 import trusted_identity_providers


MAX_ATTESTATION_AGE = timedelta(minutes=5)


def _denied():
    # Identical response for invalid, duplicate or reserved identities; never
    # reveal which account owns a digest or include raw identifier/provider.
    return IdentityBindingUnavailable('Identity binding unavailable')


def _lock_active_user(user):
    if not getattr(user, 'is_authenticated', False) or user.pk is None:
        raise _denied()
    account = get_user_model()._default_manager.select_for_update().filter(pk=user.pk).first()
    if account is None or not account.is_active:
        raise _denied()
    return account


@transaction.atomic
def bind_verified_subject(*, user, provider, verified_canonical_subject, verified_at):
    """Persist a previously independently verified identity, never raw subject.

    Return True for a new binding, False for an exact idempotent repeat.
    Existing rejected/different bindings are reserved, not reassigned.
    A DB unique constraint is the final cross-account concurrency guard.
    """
    if (os.environ.get('JOBIEW_IDENTITY_BINDING_INTERNAL_ENABLED', '0') != '1'
            or os.environ.get('JOBIEW_IDENTITY_VOTE_PROVIDER_ENABLED', '0') != '1'
            or not isinstance(provider, str) or not 1 <= len(provider) <= 40
            or provider not in trusted_identity_providers()):
        raise _denied()
    now = timezone.now()
    if (not isinstance(verified_at, datetime) or timezone.is_naive(verified_at)
            or verified_at > now or now - verified_at > MAX_ATTESTATION_AGE):
        raise _denied()
    digest = fingerprint_verified_person(verified_canonical_subject)
    account = _lock_active_user(user)
    existing = IdentityVerification.objects.select_for_update().filter(user=account).first()
    if existing is not None:
        if (existing.status == 'verified' and existing.provider == provider
                and existing.subject_digest == digest):
            return False
        # A pending row with any previous reservation is not an empty slot.
        if (existing.status != 'pending' or existing.subject_digest
                or existing.provider or existing.checked_at is not None):
            raise _denied()
    try:
        # Savepoint confines a cross-account uniqueness race so callers do
        # not receive a database exception containing the digest or details.
        with transaction.atomic():
            if existing is None:
                IdentityVerification.objects.create(user=account, status='verified',
                    provider=provider, checked_at=verified_at, subject_digest=digest)
            else:
                existing.status = 'verified'
                existing.provider = provider
                existing.checked_at = verified_at
                existing.subject_digest = digest
                existing.save(update_fields=['status', 'provider', 'checked_at', 'subject_digest'])
    except IntegrityError:
        raise _denied() from None
    return True


@transaction.atomic
def revoke_bound_identity(*, user):
    """Trusted internal operator primitive: retain reservation, stop eligibility.

    No HTTP caller is registered. Revocation is independent of feature flags
    so disabling the provider cannot prevent revoking a prior binding.
    Inactive accounts can also be revoked. Recovery needs a separate reviewed
    policy; this function never erases a digest or edits vote history.
    """
    if not getattr(user, 'is_authenticated', False) or user.pk is None:
        raise _denied()
    account = get_user_model()._default_manager.select_for_update().filter(pk=user.pk).first()
    if account is None:
        raise _denied()
    existing = IdentityVerification.objects.select_for_update().filter(user=account).first()
    if existing is None or existing.status == 'rejected':
        return False
    existing.status = 'rejected'
    existing.save(update_fields=['status'])
    return True
