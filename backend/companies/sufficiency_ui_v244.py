"""One presentation context for the configured operational sufficiency rule.

Do not change the scoring contract, or classify historical points with today's
threshold. Educational examples explicitly use the original threshold of six.
"""
from criteria_v2.sufficiency_v208 import configured_threshold


def sufficiency_context():
    threshold = configured_threshold()
    return {'sufficiency_threshold': threshold, 'sufficiency_partial_max': threshold - 1}
