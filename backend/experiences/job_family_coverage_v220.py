"""Read-only, evidence-honest coverage report for the six human-reviewed work families.

A review event is not permission to publish a source. This module does NOT
infer any occupation, backfill a family, include interviews, or read story text.
The 'listable metadata' numbers are *not* counts of publicly released scores.
"""
from .job_families_v211 import FAMILY_KEYS, JOB_FAMILY_VERSION, job_title_digest


def audited_family_coverage(*, company=None):
    """One pass over the newest event for each work experience.

    The most recent decision wins even if invalidated by title/source changes.
    An older review never becomes current again after a newer stale/unknown
    event. Unreviewed, unknown, stale and reviewed family are disjoint.
    """
    from .models import ExperienceJobFamilyEvent, PublicExperience

    work = PublicExperience.objects.filter(source_kind='work')
    events = ExperienceJobFamilyEvent.objects.filter(
        experience__source_kind='work')
    if company is not None:
        work = work.filter(company=company)
        events = events.filter(experience__company=company)
    total = work.count()
    family_counts = {key: 0 for key in sorted(FAMILY_KEYS)}
    listable_counts = {key: 0 for key in sorted(FAMILY_KEYS)}
    latest_seen = set()
    stale_count = unknown_count = 0
    records = events.order_by('experience_id', '-created_at', '-pk').values(
        'experience_id', 'family', 'version', 'source_content_sha256',
        'job_title_sha256', 'experience__content_sha256',
        'experience__job_title', 'experience__source_url',
        'experience__copyright_review',
        'experience__company_attribution_status',
        'experience__independence_status',
    )
    for record in records.iterator(chunk_size=300):
        exp_id = record['experience_id']
        if exp_id in latest_seen:
            continue
        latest_seen.add(exp_id)
        if (record['version'] != JOB_FAMILY_VERSION
                or record['source_content_sha256'] != record['experience__content_sha256']
                or record['job_title_sha256'] != job_title_digest(
                    record['experience__job_title'])
                or record['family'] not in FAMILY_KEYS | {'unknown'}):
            stale_count += 1
            continue
        family = record['family']
        if family == 'unknown':
            unknown_count += 1
            continue
        family_counts[family] += 1
        # Same minimal source-metadata conditions as the company directory,
        # but NOT an authorization check for public ratings or rights proof.
        url = record['experience__source_url'] or ''
        if (url.startswith(('https://', 'http://'))
                and record['experience__copyright_review'] != 'blocked'
                and record['experience__company_attribution_status'] != 'rejected'
                and record['experience__independence_status'] != 'duplicate'):
            listable_counts[family] += 1

    unreviewed = total - len(latest_seen)
    if unreviewed < 0:
        raise ValueError('Inconsistent work source and human family event counts')
    classified = sum(family_counts.values())
    assert classified + stale_count + unknown_count + unreviewed == total
    return {
        'taxonomy_version': JOB_FAMILY_VERSION,
        'total_work_experiences': total,
        'current_reviewed_family_count': classified,
        'current_reviewed_listable_metadata_count': sum(listable_counts.values()),
        'explicit_unknown_count': unknown_count,
        'stale_decision_count': stale_count,
        'never_reviewed_count': unreviewed,
        'by_family': family_counts,
        'listable_metadata_by_family': listable_counts,
        'source_independence_verified': False,  # Not inferred from family review.
        'score_publication_proven': False,  # Not inferred from this report.
        'contains_titles_or_source_text': False,
    }
