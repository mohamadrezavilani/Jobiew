"""Explicit, reversible candidate switch; never grants publication rights."""
import os

from django.conf import settings
from django.db import connection


def public_design_enabled():
    # Separate operator opt-in; existing homepage flag by itself is unchanged.
    if (os.environ.get('JOBIEW_PUBLIC_DESIGN_V236_ENABLED', '0') != '1'
            or os.environ.get('JOBIEW_HOMEPAGE_PUBLIC_ENABLED', '0') != '1'
            or os.environ.get('JOBIEW_STAGING_RELEASED_AI_PREVIEW_ENABLED', '0') != '0'
            or os.environ.get('JOBIEW_DISCOVERY_INDEX_V229_ENABLED', '0') != '0'):
        return False
    # DEBUG permits disposable tests only. Non-debug deployment requires the
    # existing production database; staging retains its staff-only route.
    return settings.DEBUG or (
        connection.vendor == 'postgresql'
        and str(connection.settings_dict.get('NAME')) == 'jobiew'
    )
