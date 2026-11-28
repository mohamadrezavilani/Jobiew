"""Release-gated work-family scope: intersect current human family review with
the SAME proof-checked, independently released numeric analysis rows.
Never expose unapproved per-experience material or unknown assignments.
"""
from experiences.job_families_v211 import current_family_experience_ids
from criteria_v2.publication_state_v231 import company_publication_state
from criteria_v2.sufficiency_contract_v208 import make_sufficiency
from criteria_v2.sufficiency_v208 import (
    _approved_dimension_rows, configured_threshold,
)


def published_family_summary(company, family):
    """Return a scope summary only when work scores are already public.

    First independently verify the live company release (including its latest
    event, source rights, semantic decisions and checkpoint digest); then
    intersect the approved score rows with currently valid work-family events.
    """
    state = company_publication_state(company)
    if not state['visible_now']:
        return None
    released_work = state['visible']['work']
    if not released_work or not released_work['has_scores']:
        return None
    matching = current_family_experience_ids(company, family)
    if not matching:
        return None
    rows = [(experience_id, key, score)
            for experience_id, key, score in _approved_dimension_rows(company, 'work')
            if experience_id in matching]
    scope = make_sufficiency('work', len(matching), rows,
                             threshold=configured_threshold())
    scope['used_experience_count'] = len({experience_id for experience_id, _, _ in rows})
    return {
        'has_scores': scope['has_scores'],
        'scope': scope,
    }
