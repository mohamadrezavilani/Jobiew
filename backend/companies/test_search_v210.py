"""Persian name equivalence without raw SQL, added to existing public entry points."""
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse
from django.test import RequestFactory

from companies.models import Company
from companies.search_v210 import normalized_name_search, search_companies
from companies.homepage_preview_v219 import homepage_context


class PersianCompanySearchV210Tests(TestCase):
    @classmethod
    def setUpTestData(cls):
        for pk, name in (
            ('search-210-1', 'کافه‌بازار'),
            ('search-210-2', 'ديجي كالا'),
            ('search-210-3', 'فن‌آوری برتر'),
        ):
            Company.objects.create(
                id=pk, display_name=name, source_name='archive',
                source_url='https://example.test/' + pk,
            )

    def test_uses_persian_yeh_kaf_and_ignores_optional_spaces(self):
        tests = (
            ('كافه بازار', 'search-210-1'),
            ('کافه‌بازار', 'search-210-1'),
            ('کافهبازار', 'search-210-1'),
            ('دیجیکالا', 'search-210-2'),
            ('ديجي‌كالا', 'search-210-2'),
            ('فناوری', 'search-210-3'),
        )
        for query, expected in tests:
            with self.subTest(query=query):
                ids = list(search_companies(Company.objects.all(), query)
                           .values_list('pk', flat=True))
                self.assertEqual(ids, [expected])

    def test_original_database_names_remain_unchanged(self):
        self.assertEqual(Company.objects.get(pk='search-210-1').display_name, 'کافه‌بازار')
        self.assertEqual(Company.objects.get(pk='search-210-2').display_name, 'ديجي كالا')
        self.assertEqual(normalized_name_search('  كافه‌ بازار  '), 'کافهبازار')

    def test_directory_and_homepage_context_use_same_semantics(self):
        with patch.dict('os.environ', {'JOBIEW_HOMEPAGE_PUBLIC_ENABLED': '0'}):
            directory = self.client.get(reverse('company-index'), {'q': 'كافه بازار'})
        self.assertContains(directory, 'کافه‌بازار')
        self.assertNotContains(directory, 'ديجي كالا')
        factory = RequestFactory()
        context = homepage_context(factory.get('/', {'q': 'كافه بازار'}))
        self.assertEqual([c.pk for c in context['page'].object_list], ['search-210-1'])

    def test_empty_query_does_not_discard_directory(self):
        qs = search_companies(Company.objects.all(), '  ')
        self.assertEqual(qs.count(), 3)

    def test_sql_injection_like_text_is_only_a_search_literal(self):
        query = "' OR 1=1 --"
        self.assertEqual(search_companies(Company.objects.all(), query).count(), 0)
        with patch.dict('os.environ', {'JOBIEW_HOMEPAGE_PUBLIC_ENABLED': '0'}):
            response = self.client.get(reverse('company-index'), {'q': '<script>alert(1)</script>'})
        self.assertNotIn(b'<script>alert(1)</script>', response.content)
