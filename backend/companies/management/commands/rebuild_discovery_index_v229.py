"""Staging-only opt-in batched numeric read-index rebuild; default dry-run.

Use only after separate staging DB, approved source rights and PostgreSQL
triggers are installed. Never bootstrap review, source rights or publication.
"""
import json
import os

from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from companies.discovery_index_v229 import (
    MAX_BUILD_BATCH, build_index_batch,
)


class Command(BaseCommand):
    help = ('Incremental, staging-only and manually acknowledged six-axis '
            'public-source index builder. Dry-run by default; never use '
            'on the production database jobiew.')

    def add_arguments(self, parser):
        parser.add_argument('--limit', type=int, default=1)
        parser.add_argument('--apply', action='store_true')
        parser.add_argument('--acknowledge-staging-only', action='store_true')

    def handle(self, *args, **opts):
        if (opts['limit'] < 1 or opts['limit'] > MAX_BUILD_BATCH):
            raise CommandError('INDEX_BATCH_LIMIT_MUST_BE_1_TO_5')
        if opts['apply'] and not opts['acknowledge_staging_only']:
            raise CommandError('STAGING_ONLY_BUILD_REQUIRES_EXPLICIT_ACKNOWLEDGEMENT')
        db = str(connection.settings_dict.get('NAME') or '')
        expected = os.environ.get('JOBIEW_STAGING_DB_NAME', '')
        if (connection.vendor != 'postgresql' or not expected
                or expected == 'jobiew' or db != expected):
            raise CommandError('INDEX_BUILD_REQUIRES_ISOLATED_POSTGRESQL_STAGING')
        try:
            result = build_index_batch(limit=opts['limit'], apply=opts['apply'])
        except ValueError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(json.dumps(result, ensure_ascii=False, sort_keys=True))
        self.stdout.write('INDEX_STAGING_ONLY_NO_PUBLIC_CUTOVER')
