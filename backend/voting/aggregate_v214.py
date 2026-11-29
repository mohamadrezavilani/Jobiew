"""Read-only, identity-gated private aggregation of *active* real six-axis votes.

Not connected to any public endpoint, chart, or company discovery scorecard.
Only future owner-approved activation may expose its numeric-only result.
"""
from decimal import Decimal, ROUND_HALF_UP

from django.utils import timezone

from companies.public_scorecard_v210 import blank_source
from criteria_v2.registry import axes_for
from criteria_v2.sufficiency_v208 import configured_threshold
from experiences.job_families_v211 import FAMILY_KEYS

from .models import ActiveVote
from .six_votes_v213 import (
    SIX_VERSION, VoteDenied, _DIGEST_PATTERN, six_voting_enabled,
    trusted_identity_providers, validate_six_scores,
)


def _blank_users(kind):
    source = blank_source(kind)
    for axis in source['axes']:
        axis['distribution'] = {'1-4': 0, '5-7': 0, '8-10': 0}
    return source


def aggregate_verified_active_votes(company, kind, *, family=None):
    """Return only numeric aggregates; never include user or provider identifiers.

    Every vote is drawn from the *single* current ActiveVote pointer, with
    a current trusted identity binding. Legacy revisions, revoked identities,
    duplicate historical votes and mismatched work-family scopes are ignored.
    """
    axes = axes_for(kind)
    if family is not None and (kind != 'work' or family not in FAMILY_KEYS):
        raise ValueError('Invalid job-family scope for a direct vote')
    empty = _blank_users(kind)
    if (not six_voting_enabled() or not company.vote_enabled or
            company.identity_status != 'verified' or company.tech_status != 'verified'):
        return empty
    trusted = trusted_identity_providers()
    if not trusted:
        return empty
    votes = (ActiveVote.objects.filter(
        revision__company=company, revision__source_kind=kind,
        revision__criteria_version=SIX_VERSION,
        user__is_active=True,
        user__workplace_identity__status='verified',
        user__workplace_identity__provider__in=trusted,
        user__workplace_identity__checked_at__isnull=False,
        user__workplace_identity__checked_at__lte=timezone.now(),
        user__workplace_identity__subject_digest__isnull=False,
    ).select_related('revision', 'user__workplace_identity'))
    if family is not None:
        votes = votes.filter(revision__job_family=family)
    values = {a.key: [] for a in axes}
    accepted = 0
    for active in votes.iterator(chunk_size=200):
        identity = active.user.workplace_identity
        if not _DIGEST_PATTERN.fullmatch(identity.subject_digest or ''):
            continue
        revision = active.revision
        # QuerySet.update/bulk operations bypass ActiveVote.clean(). On reads,
        # independently reject a corrupted cross-user pointer rather than
        # lending a verified account's identity to another person's scores.
        if revision.user_id != active.user_id:
            continue
        try:
            valid = validate_six_scores(
                kind, revision.scores, family=revision.job_family or None)
        except VoteDenied:
            continue  # Fail closed on malformed or tampered legacy-like data.
        accepted += 1
        for axis in axes:
            value = valid[axis.key]
            if value is not None:
                values[axis.key].append(value)
    if not accepted:
        return empty
    threshold = configured_threshold()
    output = []
    for axis in axes:
        scores = values[axis.key]
        count = len(scores)  # One currently active revision per identity-bound user.
        distribution = {
            '1-4': sum(v <= 4 for v in scores),
            '5-7': sum(5 <= v <= 7 for v in scores),
            '8-10': sum(v >= 8 for v in scores),
        }
        score = (float((Decimal(sum(scores)) / Decimal(count)).quantize(
            Decimal('0.1'), rounding=ROUND_HALF_UP)) if count else None)
        output.append({
            'key': axis.key, 'label': axis.label,
            'score': score, 'count': count,
            'sufficiency': ('sufficient' if count >= threshold else 'partial')
            if count else 'insufficient',
            'distribution': distribution,
        })
    scored = sum(x['score'] is not None for x in output)
    return {
        'available': bool(scored),
        'coverage_count': accepted,
        'scored_axes': scored,
        'full_coverage': scored == 6,
        'all_sufficient': all(x['sufficiency'] == 'sufficient' for x in output),
        'axes': output,
    }
