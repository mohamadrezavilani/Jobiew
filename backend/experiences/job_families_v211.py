"""Human-reviewed, versioned job-family taxonomy for work experiences only.

No keyword matching or AI guesses can classify a job title automatically.
A source/title change invalidates the decision until a new audit event.
"""
import hashlib


JOB_FAMILY_VERSION = 'job_family_v1'
JOB_FAMILIES = (
    ('tech_product_data', 'فناوری، محصول و داده'),
    ('operations_execution', 'عملیات، تولید و اجرا'),
    ('logistics_field', 'لجستیک، حمل‌ونقل و خدمات میدانی'),
    ('sales_marketing', 'فروش، بازاریابی و توسعه کسب‌وکار'),
    ('customer_support', 'پشتیبانی و ارتباط با مشتری'),
    ('corporate_functions', 'مالی، منابع انسانی و امور سازمانی'),
)
FAMILY_CHOICES = JOB_FAMILIES + (('unknown', 'نامشخص / قابل دسته‌بندی نیست'),)
FAMILY_KEYS = {key for key, _ in JOB_FAMILIES}


def job_title_digest(title):
    return hashlib.sha256((title or '').encode('utf8')).hexdigest()


def current_family_experience_ids(company, family):
    """IDs with the latest valid human assignment for a company & family.

    A newer 'unknown', changed content/title hash, or unclassified work item
    fails closed. One work experience can only belong to one current family.
    This reads the record history; it never guesses from the job title.
    """
    if family not in FAMILY_KEYS:
        raise ValueError('Invalid job-family key')
    from experiences.models import ExperienceJobFamilyEvent

    rows = (ExperienceJobFamilyEvent.objects.filter(
        experience__company=company,
        experience__source_kind='work',
    ).select_related('experience')
     .order_by('experience_id', '-created_at', '-pk'))
    observed = set()
    accepted = set()
    for row in rows.iterator(chunk_size=500):
        experience = row.experience
        if experience.pk in observed:
            continue
        observed.add(experience.pk)
        if row.version != JOB_FAMILY_VERSION:
            continue
        if row.source_content_sha256 != experience.content_sha256:
            continue
        if row.job_title_sha256 != job_title_digest(experience.job_title):
            continue
        if row.family == family:
            accepted.add(experience.pk)
    return accepted
