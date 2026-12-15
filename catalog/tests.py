from decimal import Decimal
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from openpyxl import Workbook, load_workbook

from accounts.models import Tenant, User
from measurements.models import Measurement, MeasurementValue

from .importers import import_articles, import_elements
from .models import Article, ArticleElement, Category, CategoryElement, Element
from .nominal import size_sort_key
from .validators import ean13_is_valid


class Ean13Tests(SimpleTestCase):
    def test_valid_barcodes(self):
        for code in ['4006381333931', '5901234123457', '9780201379624']:
            self.assertTrue(ean13_is_valid(code), code)

    def test_invalid_barcodes(self):
        for code in ['4006381333932', '400638133393', '40063813339310', '40063813339A1', '']:
            self.assertFalse(ean13_is_valid(code), code)


class CatalogTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant_a = Tenant.objects.create(code='A', name='Company A')
        cls.tenant_b = Tenant.objects.create(code='B', name='Company B')
        cls.admin_a = User.objects.create_user('admin', tenant=cls.tenant_a, role='admin')
        cls.user_a = User.objects.create_user('operator', tenant=cls.tenant_a, role='user')
        cls.admin_b = User.objects.create_user('admin', tenant=cls.tenant_b, role='admin')
        cls.category_a = Category.objects.create(tenant=cls.tenant_a, code='NIKE', name='Nike', created_by=cls.admin_a)
        cls.category_b = Category.objects.create(tenant=cls.tenant_b, code='NIKE', name='Nike B', created_by=cls.admin_b)

    def setUp(self):
        self.client.force_login(self.admin_a)


class CategoryViewTests(CatalogTestCase):
    def test_list_shows_only_own_categories(self):
        response = self.client.get(reverse('catalog:category_list'))
        self.assertEqual(list(response.context['object_list']), [self.category_a])

    def test_regular_user_is_denied(self):
        self.client.force_login(self.user_a)
        self.assertEqual(self.client.get(reverse('catalog:category_list')).status_code, 403)
        self.assertEqual(self.client.get(reverse('catalog:category_create')).status_code, 403)

    def test_create_sets_tenant_and_creator(self):
        response = self.client.post(reverse('catalog:category_create'), {'code': ' ADI ', 'name': 'Adidas'})
        self.assertRedirects(response, reverse('catalog:category_list'))
        category = Category.objects.get(tenant=self.tenant_a, code='ADI')
        self.assertEqual(category.created_by, self.admin_a)
        self.assertIsNone(category.updated_at)

    def test_duplicate_code_in_same_tenant_is_rejected(self):
        response = self.client.post(reverse('catalog:category_create'), {'code': 'NIKE', 'name': 'Again'})
        self.assertContains(response, 'A category with this code already exists.')

    def test_same_code_in_other_tenant_is_allowed(self):
        self.client.force_login(self.admin_b)
        response = self.client.post(reverse('catalog:category_create'), {'code': 'ADI', 'name': 'Adidas'})
        self.assertRedirects(response, reverse('catalog:category_list'))

    def test_update_records_who_changed(self):
        url = reverse('catalog:category_update', args=[self.category_a.pk])
        self.client.post(url, {'code': 'NIKE', 'name': 'Nike Inc.'})
        self.category_a.refresh_from_db()
        self.assertEqual(self.category_a.name, 'Nike Inc.')
        self.assertEqual(self.category_a.updated_by, self.admin_a)
        self.assertIsNotNone(self.category_a.updated_at)

    def test_saving_without_changes_does_not_record_update(self):
        url = reverse('catalog:category_update', args=[self.category_a.pk])
        self.client.post(url, {'code': 'NIKE', 'name': 'Nike'})
        self.category_a.refresh_from_db()
        self.assertIsNone(self.category_a.updated_at)

    def test_other_tenants_category_is_not_found(self):
        self.assertEqual(self.client.get(reverse('catalog:category_update', args=[self.category_b.pk])).status_code, 404)
        response = self.client.post(reverse('catalog:category_toggle_active', args=[self.category_b.pk]))
        self.assertEqual(response.status_code, 404)

    def test_toggle_active(self):
        url = reverse('catalog:category_toggle_active', args=[self.category_a.pk])
        self.client.post(url)
        self.category_a.refresh_from_db()
        self.assertFalse(self.category_a.is_active)
        self.client.post(url)
        self.category_a.refresh_from_db()
        self.assertTrue(self.category_a.is_active)

    def test_toggle_does_not_redirect_to_other_sites(self):
        url = reverse('catalog:category_toggle_active', args=[self.category_a.pk])
        response = self.client.post(url, {'next': 'https://example.com/'})
        self.assertRedirects(response, reverse('catalog:category_list'))


class ElementViewTests(CatalogTestCase):
    def test_create_element(self):
        data = {'code': 'L1', 'name': 'Length', 'unit': 'cm'}
        response = self.client.post(reverse('catalog:element_create'), data)
        self.assertRedirects(response, reverse('catalog:element_list'))
        element = Element.objects.get(code='L1')
        self.assertEqual((element.tenant, element.created_by), (self.tenant_a, self.admin_a))

    def test_duplicate_code_in_tenant_is_rejected_but_allowed_in_other_tenant(self):
        data = {'code': 'L1', 'name': 'Length', 'unit': 'cm'}
        self.client.post(reverse('catalog:element_create'), data)
        response = self.client.post(reverse('catalog:element_create'), {**data, 'name': 'Other'})
        self.assertContains(response, 'An element with this code already exists.')
        self.client.force_login(self.admin_b)
        self.assertRedirects(self.client.post(reverse('catalog:element_create'), data),
                             reverse('catalog:element_list'))

    def test_list_status_filter(self):
        common = {'tenant': self.tenant_a, 'unit': 'cm', 'created_by': self.admin_a}
        Element.objects.create(code='L1', name='Length', **common)
        Element.objects.create(code='W1', name='Width', is_active=False, **common)
        url = reverse('catalog:element_list')

        def codes(params):
            return [e.code for e in self.client.get(url, params).context['object_list']]

        self.assertEqual(codes({}), ['L1'])
        self.assertEqual(codes({'status': 'inactive'}), ['W1'])
        self.assertEqual(codes({'status': 'all'}), ['L1', 'W1'])

    def test_regular_user_is_denied(self):
        self.client.force_login(self.user_a)
        self.assertEqual(self.client.get(reverse('catalog:element_list')).status_code, 403)
        self.assertEqual(self.client.get(reverse('catalog:element_import')).status_code, 403)
        self.assertEqual(self.client.get(reverse('catalog:element_export', args=['csv'])).status_code, 403)

    def test_code_is_saved_in_upper_case_and_compared_regardless_of_case(self):
        self.client.post(reverse('catalog:element_create'), {'code': ' b05 ', 'name': 'Length', 'unit': 'cm'})
        self.assertEqual(Element.objects.get().code, 'B05')
        response = self.client.post(reverse('catalog:element_create'), {'code': 'B05', 'name': 'Other', 'unit': 'cm'})
        self.assertContains(response, 'An element with this code already exists.')

    def test_export_follows_status_filter_and_lists_categories(self):
        common = {'tenant': self.tenant_a, 'unit': 'cm', 'created_by': self.admin_a}
        length = Element.objects.create(code='L1', name='Length', **common)
        Element.objects.create(code='W1', name='Width', is_active=False, **common)
        other = Category.objects.create(tenant=self.tenant_a, code='ADIDAS', name='Adidas', created_by=self.admin_a)
        for category in (self.category_a, other):
            CategoryElement.objects.create(tenant=self.tenant_a, category=category, element=length, sort_order=10,
                                           created_by=self.admin_a)

        response = self.client.get(reverse('catalog:element_export', args=['xlsx']), {'status': 'all'})
        rows = list(load_workbook(BytesIO(response.content)).active.values)
        self.assertEqual(rows[0][:5], ('Code', 'Name', 'Unit', 'Categories', 'Active'))
        self.assertEqual([row[:5] for row in rows[1:]], [
            ('L1', 'Length', 'cm', 'ADIDAS, NIKE', 'Yes'),
            ('W1', 'Width', 'cm', None, 'No'),
        ])

        lines = self.client.get(reverse('catalog:element_export', args=['csv'])).content.decode('utf-8-sig').splitlines()
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[1].startswith('L1;Length;cm;ADIDAS, NIKE;Yes;admin;'))


class ElementImportTests(CatalogTestCase):
    HEADER = 'code;name;unit\n'

    def run_import(self, rows, tenant=None, user=None):
        return import_elements((self.HEADER + rows).encode(), tenant or self.tenant_a, user or self.admin_a)

    def test_creates_elements_in_upper_case(self):
        result = self.run_import('b05;Lunghezza;cm\nC01;Vita;cm\n')
        self.assertEqual((result.created, result.rejected), (2, []))
        self.assertEqual(list(Element.objects.values_list('code', 'name', 'unit', 'created_by')),
                         [('B05', 'Lunghezza', 'cm', self.admin_a.pk), ('C01', 'Vita', 'cm', self.admin_a.pk)])

    def test_existing_codes_are_rejected_also_when_inactive(self):
        self.run_import('B05;Lunghezza;cm\nC01;Vita;cm\n')
        Element.objects.filter(code='C01').update(is_active=False)
        result = self.run_import('b05;Other;mm\nC01;Other;mm\nD;Nuovo;cm\n')
        self.assertEqual(result.created, 1)
        self.assertEqual([(row.line, row.reasons) for row in result.rejected], [
            (2, ['Element "B05" already exists.']),
            (3, ['Element "C01" already exists and is inactive.']),
        ])
        self.assertEqual(Element.objects.get(code='B05').name, 'Lunghezza')

    def test_invalid_rows_are_rejected(self):
        result = self.run_import(
            'A1;Name;cm\n'               # line 2: valid
            'A2;;cm\n'                   # 3: empty name
            'A3;Name\n'                  # 4: missing column
            'A4;Name;cm;x\n'             # 5: too many columns
            f'{"X" * 21};Name;cm\n'      # 6: code too long
            'a5;Name;cm\nA5;Other;cm\n'  # 7, 8: same code twice in the file
        )
        self.assertEqual(result.created, 1)
        self.assertEqual([(row.line, row.reasons) for row in result.rejected], [
            (3, ['Name is empty.']),
            (4, ['Expected 3 columns, found 2.']),
            (5, ['Too many columns.']),
            (6, ['Code is longer than 20 characters.']),
            (7, ['Code appears more than once in the file.']),
            (8, ['Code appears more than once in the file.']),
        ])

    def test_other_tenant_codes_do_not_matter(self):
        self.run_import('B05;Lunghezza;cm\n', self.tenant_b, self.admin_b)
        self.assertEqual(self.run_import('B05;Lunghezza;cm\n').created, 1)

    def test_upload_shows_result(self):
        file = SimpleUploadedFile('elements.csv', b'h\nB05;Lunghezza;cm\nB05;Again;cm\n')
        response = self.client.post(reverse('catalog:element_import'), {'file': file})
        self.assertEqual(response.context['result'].created, 0)
        self.assertContains(response, 'Code appears more than once in the file.')


class CategoryElementTests(CatalogTestCase):
    def setUp(self):
        super().setUp()
        common = {'tenant': self.tenant_a, 'unit': 'cm', 'created_by': self.admin_a}
        self.length = Element.objects.create(code='L', name='Length', **common)
        self.width = Element.objects.create(code='W', name='Width', **common)
        self.url = reverse('catalog:category_elements', args=[self.category_a.pk])

    def add(self, element, sort_order):
        return self.client.post(self.url, {'element': element.pk, 'sort_order': sort_order})

    def test_add_element_to_category(self):
        self.assertRedirects(self.add(self.length, 10), self.url)
        link = CategoryElement.objects.get()
        self.assertEqual((link.tenant, link.category, link.element, link.sort_order, link.created_by),
                         (self.tenant_a, self.category_a, self.length, 10, self.admin_a))

    def test_same_element_in_several_categories_with_own_order(self):
        category_2 = Category.objects.create(tenant=self.tenant_a, code='ADI', name='Adidas', created_by=self.admin_a)
        self.add(self.length, 10)
        self.client.post(reverse('catalog:category_elements', args=[category_2.pk]),
                         {'element': self.length.pk, 'sort_order': 50})
        self.assertEqual(sorted(CategoryElement.objects.values_list('category__code', 'sort_order')),
                         [('ADI', 50), ('NIKE', 10)])

    def test_suggested_sort_order(self):
        self.assertEqual(self.client.get(self.url).context['form']['sort_order'].value(), 10)
        self.add(self.length, 35)
        self.assertEqual(self.client.get(self.url).context['form']['sort_order'].value(), 45)

    def test_element_already_in_category_and_inactive_elements_are_not_offered(self):
        self.add(self.length, 10)
        Element.objects.create(tenant=self.tenant_a, code='X', name='Old', unit='cm', is_active=False,
                               created_by=self.admin_a)
        offered = list(self.client.get(self.url).context['form'].fields['element'].queryset)
        self.assertEqual(offered, [self.width])

    def test_other_tenants_element_cannot_be_added(self):
        other = Element.objects.create(tenant=self.tenant_b, code='L', name='Length', unit='cm',
                                       created_by=self.admin_b)
        response = self.add(other, 10)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(CategoryElement.objects.exists())

    def test_duplicate_sort_order_is_rejected(self):
        self.add(self.length, 10)
        response = self.add(self.width, 10)
        self.assertContains(response, 'This category already has an element with this sort order.')

    def test_change_sort_order(self):
        self.add(self.length, 10)
        self.add(self.width, 20)
        link = CategoryElement.objects.get(element=self.length)
        url = reverse('catalog:category_element_update', args=[link.pk])
        self.client.post(url, {'sort_order': 30})
        link.refresh_from_db()
        self.assertEqual((link.sort_order, link.updated_by), (30, self.admin_a))
        # A sort order taken by another element is refused
        self.client.post(url, {'sort_order': 20})
        link.refresh_from_db()
        self.assertEqual(link.sort_order, 30)

    def test_remove_element_from_category(self):
        self.add(self.length, 10)
        link = CategoryElement.objects.get()
        self.assertRedirects(self.client.post(reverse('catalog:category_element_delete', args=[link.pk])), self.url)
        self.assertFalse(CategoryElement.objects.exists())
        self.assertTrue(Element.objects.filter(pk=self.length.pk).exists())

    def test_other_tenants_category_is_not_found(self):
        self.assertEqual(
            self.client.get(reverse('catalog:category_elements', args=[self.category_b.pk])).status_code, 404)

    def test_active_elements_in_sort_order(self):
        self.add(self.width, 10)
        self.add(self.length, 20)
        self.assertEqual(CategoryElement.active_elements(self.category_a), [self.width, self.length])
        Element.objects.filter(pk=self.width.pk).update(is_active=False)
        self.assertEqual(CategoryElement.active_elements(self.category_a), [self.length])


class ArticleImportTests(CatalogTestCase):
    HEADER = 'code;color;size;category;barcode\n'

    def run_import(self, rows, encoding='utf-8'):
        return import_articles((self.HEADER + rows).encode(encoding), self.tenant_a, self.admin_a)

    def reasons(self, result):
        return {row.line: ' '.join(row.reasons) for row in result.rejected}

    def test_creates_articles_and_matches_category_case_insensitively(self):
        result = self.run_import('A1;BLACK;M;nike;4006381333931\nA2;WHITE;L;NIKE;5901234123457\n')
        self.assertEqual((result.created, result.updated, result.unchanged, result.rejected), (2, 0, 0, []))
        article = Article.objects.get(barcode='4006381333931')
        self.assertEqual((article.code, article.category, article.tenant, article.created_by),
                         ('A1', self.category_a, self.tenant_a, self.admin_a))

    def test_existing_barcode_is_updated_and_unchanged_is_counted(self):
        self.run_import('A1;BLACK;M;NIKE;4006381333931\nA2;WHITE;L;NIKE;5901234123457\n')
        result = self.run_import('A1;RED;M;NIKE;4006381333931\nA2;WHITE;L;NIKE;5901234123457\n')
        self.assertEqual((result.created, result.updated, result.unchanged), (0, 1, 1))
        article = Article.objects.get(barcode='4006381333931')
        self.assertEqual((article.color, article.updated_by), ('RED', self.admin_a))
        self.assertIsNone(Article.objects.get(barcode='5901234123457').updated_at)

    def test_inactive_article_is_updated_but_stays_inactive(self):
        self.run_import('A1;BLACK;M;NIKE;4006381333931\n')
        Article.objects.update(is_active=False)
        self.run_import('A1;RED;M;NIKE;4006381333931\n')
        article = Article.objects.get()
        self.assertEqual((article.color, article.is_active), ('RED', False))

    def test_invalid_rows_are_rejected_and_valid_ones_imported(self):
        Category.objects.create(tenant=self.tenant_a, code='OLD', name='Old', is_active=False, created_by=self.admin_a)
        result = self.run_import(
            'A1;BLACK;M;NIKE;4006381333931\n'  # line 2: valid
            'A2;BLACK;M;PUMA;5901234123457\n'  # 3: unknown category
            'A3;BLACK;M;OLD;5901234123457\n'  # 4: inactive category
            'A4;BLACK;M;NIKE;4006381333932\n'  # 5: wrong check digit
            'A5;;M;NIKE;9780201379624\n'  # 6: empty color
            'A6;BLACK;M;NIKE\n'  # 7: missing column
            'A7;VERYLONGCOLOR;M;NIKE;9780201379624\n'  # 8: color too long
            'A8;BLACK;M;NIKE;3,85011E+12\n'  # 9: barcode mangled by Excel
        )
        self.assertEqual(result.created, 1)
        reasons = self.reasons(result)
        self.assertEqual(sorted(reasons), [3, 4, 5, 6, 7, 8, 9])
        self.assertIn('does not exist', reasons[3])
        self.assertIn('inactive', reasons[4])
        self.assertIn('not a valid EAN-13', reasons[5])
        self.assertIn('Color is empty', reasons[6])
        self.assertIn('Expected 5 columns', reasons[7])
        self.assertIn('longer than 10', reasons[8])
        self.assertIn('not a valid EAN-13', reasons[9])

    def test_barcode_twice_in_file_rejects_both_rows(self):
        result = self.run_import('A1;BLACK;M;NIKE;4006381333931\nA2;WHITE;L;NIKE;4006381333931\n')
        self.assertEqual(result.created, 0)
        self.assertEqual(sorted(self.reasons(result)), [2, 3])

    def test_windows_1250_file_and_empty_rows(self):
        result = self.run_import('A1;ŽUTA;M;NIKE;4006381333931\n;;;;\n\n', encoding='cp1250')
        self.assertEqual((result.created, result.rejected), (1, []))
        self.assertEqual(Article.objects.get().color, 'ŽUTA')

    def test_trailing_empty_columns_are_allowed_but_extra_values_are_not(self):
        result = self.run_import('A1;BLACK;M;NIKE;4006381333931;;\nA2;BLACK;M;NIKE;5901234123457;x\n')
        self.assertEqual(result.created, 1)
        self.assertIn('Too many columns', self.reasons(result)[3])

    def test_code_color_and_size_are_converted_to_upper_case(self):
        self.run_import('ucc105h;black;xl;NIKE;4006381333931\n')
        article = Article.objects.get()
        self.assertEqual((article.code, article.color, article.size), ('UCC105H', 'BLACK', 'XL'))

    def test_same_variant_twice_in_file_rejects_both_rows(self):
        # Differs only in case, which does not matter after conversion to upper case
        result = self.run_import('A1;BLACK;M;NIKE;4006381333931\na1;black;m;NIKE;5901234123457\n')
        self.assertEqual(result.created, 0)
        reasons = self.reasons(result)
        self.assertEqual(sorted(reasons), [2, 3])
        self.assertIn('same code, color and size appear more than once', reasons[3])

    def test_variant_existing_under_other_barcode_is_rejected(self):
        self.run_import('A1;BLACK;M;NIKE;4006381333931\n')
        result = self.run_import('A1;BLACK;M;NIKE;5901234123457\n')
        self.assertEqual(result.created, 0)
        self.assertIn('already exists (barcode 4006381333931)', self.reasons(result)[2])

    def test_update_cannot_change_article_into_existing_variant(self):
        self.run_import('A1;BLACK;M;NIKE;4006381333931\nA2;BLACK;M;NIKE;5901234123457\n')
        result = self.run_import('A1;BLACK;M;NIKE;5901234123457\n')
        self.assertEqual(result.updated, 0)
        self.assertIn('already exists (barcode 4006381333931)', self.reasons(result)[2])
        self.assertEqual(Article.objects.get(barcode='5901234123457').code, 'A2')

    def test_import_does_not_touch_other_tenant(self):
        import_articles((self.HEADER + 'B1;BLACK;M;NIKE;4006381333931\n').encode(), self.tenant_b, self.admin_b)
        result = self.run_import('A1;BLACK;M;NIKE;4006381333931\n')
        self.assertEqual(result.created, 1)
        self.assertEqual(Article.objects.get(tenant=self.tenant_b).code, 'B1')


class InvalidImportFileTests(CatalogTestCase):
    def upload(self, url_name, content):
        file = SimpleUploadedFile('data.csv', content)
        return self.client.post(reverse(url_name), {'file': file})

    def test_non_csv_files_get_a_message_instead_of_an_error(self):
        files = [
            b'PK\x03\x04\x14\x00\x06\x00',                                 # Excel workbook (zip)
            'code;name;unit\nB05;Lunghezza;cm\n'.encode('utf-16'),        # UTF-16 text
            b'h\nA1;\x81\x98;M;NIKE;4006381333931\n',                      # neither UTF-8 nor Windows-1250
            b'h\n"' + b'x' * 140000 + b'\n',                               # quote never closed, huge field
        ]
        for url_name in ('catalog:article_import', 'catalog:element_import'):
            for content in files:
                response = self.upload(url_name, content)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, 'The file cannot be read as CSV.')
        self.assertFalse(Article.objects.exists() or Element.objects.exists())

    def test_reimport_of_unchanged_articles_runs_a_fixed_number_of_queries(self):
        def rows(count):
            barcodes = ['4006381333931', '5901234123457', '9780201379624', '4012345678901', '0012345678905']
            return ''.join(f'A{i};BLACK;M;NIKE;{barcodes[i]}\n' for i in range(count)).encode()

        import_articles(b'h\n' + rows(5), self.tenant_a, self.admin_a)
        with CaptureQueriesContext(connection) as two:
            import_articles(b'h\n' + rows(2), self.tenant_a, self.admin_a)
        with CaptureQueriesContext(connection) as five:
            result = import_articles(b'h\n' + rows(5), self.tenant_a, self.admin_a)
        self.assertEqual(result.unchanged, 5)
        self.assertEqual(len(two), len(five))


class ArticleViewTests(CatalogTestCase):
    def test_upload_shows_result(self):
        file = SimpleUploadedFile('articles.csv', b'h\nA1;BLACK;M;NIKE;4006381333931\nA2;X;M;PUMA;5901234123457\n')
        response = self.client.post(reverse('catalog:article_import'), {'file': file})
        self.assertEqual(response.context['result'].created, 1)
        self.assertContains(response, 'Category &quot;PUMA&quot; does not exist.')

    def test_regular_user_cannot_import(self):
        self.client.force_login(self.user_a)
        self.assertEqual(self.client.get(reverse('catalog:article_import')).status_code, 403)

    def test_manual_create_and_duplicate_barcode(self):
        data = {'code': 'A1', 'color': 'BLACK', 'size': 'M', 'category': self.category_a.pk, 'barcode': '4006381333931'}
        response = self.client.post(reverse('catalog:article_create'), data)
        self.assertRedirects(response, reverse('catalog:article_list'))
        response = self.client.post(reverse('catalog:article_create'), {**data, 'code': 'A2'})
        self.assertContains(response, 'An article with this barcode already exists.')

    def test_manual_create_converts_to_upper_case_and_rejects_existing_variant(self):
        data = {'code': 'a1', 'color': 'black', 'size': 'm', 'category': self.category_a.pk, 'barcode': '4006381333931'}
        self.client.post(reverse('catalog:article_create'), data)
        article = Article.objects.get()
        self.assertEqual((article.code, article.color, article.size), ('A1', 'BLACK', 'M'))
        response = self.client.post(reverse('catalog:article_create'), {**data, 'barcode': '5901234123457'})
        self.assertContains(response, 'An article with this code, color and size already exists (barcode 4006381333931).')

    def test_editing_article_keeps_its_own_variant(self):
        data = {'code': 'A1', 'color': 'BLACK', 'size': 'M', 'category': self.category_a.pk, 'barcode': '4006381333931'}
        self.client.post(reverse('catalog:article_create'), data)
        url = reverse('catalog:article_update', args=[Article.objects.get().pk])
        self.assertRedirects(self.client.post(url, data), reverse('catalog:article_list'))

    def test_manual_create_rejects_invalid_barcode(self):
        data = {'code': 'A1', 'color': 'BLACK', 'size': 'M', 'category': self.category_a.pk, 'barcode': '4006381333932'}
        response = self.client.post(reverse('catalog:article_create'), data)
        self.assertContains(response, 'is not a valid EAN-13 barcode.')

    def test_list_search_and_filters(self):
        import_articles(b'h\nA1;BLACK;M;NIKE;4006381333931\nB2;BLACK;M;NIKE;5901234123457\n',
                        self.tenant_a, self.admin_a)
        Article.objects.filter(code='B2').update(is_active=False)
        url = reverse('catalog:article_list')

        def codes(params):
            return [a.code for a in self.client.get(url, params).context['object_list']]

        self.assertEqual(codes({}), ['A1'])
        self.assertEqual(codes({'status': 'all'}), ['A1', 'B2'])
        self.assertEqual(codes({'status': 'all', 'q': '590123'}), ['B2'])

    def test_list_search_by_color_and_size(self):
        Article.objects.bulk_create([
            Article(tenant=self.tenant_a, code=code, color=color, size=size, category=self.category_a,
                    barcode=f'{index:013d}', created_by=self.admin_a)
            for index, (code, color, size) in enumerate(
                [('A1', 'BLACK', 'S'), ('A1', 'BLACK', 'XS'), ('A1', 'RED', 'S'), ('B2', 'BLACK', 'M')], start=1)
        ])
        url = reverse('catalog:article_list')

        def found(params):
            return [(a.code, a.color, a.size) for a in self.client.get(url, params).context['object_list']]

        self.assertEqual(found({'color': 'black'}), [('A1', 'BLACK', 'S'), ('A1', 'BLACK', 'XS'), ('B2', 'BLACK', 'M')])
        # The whole size: S does not find XS
        self.assertEqual(found({'size': 's'}), [('A1', 'BLACK', 'S'), ('A1', 'RED', 'S')])
        self.assertEqual(found({'q': 'a1', 'color': 'BLACK', 'size': 'XS'}), [('A1', 'BLACK', 'XS')])
        self.assertEqual(found({'color': 'BLA'}), [])
        # The export follows the same filters
        response = self.client.get(reverse('catalog:article_export', args=['csv']), {'color': 'red'})
        self.assertEqual(len(response.content.decode('utf-8-sig').strip().splitlines()), 2)

    def test_category_code_is_unique_regardless_of_case(self):
        response = self.client.post(reverse('catalog:category_create'), {'code': 'nike', 'name': 'Lowercase'})
        self.assertContains(response, 'A category with this code already exists.')

    def test_export_follows_list_filters(self):
        import_articles(b'h\nA1;BLACK;M;NIKE;4006381333931\nB2;BLACK;M;NIKE;5901234123457\n',
                        self.tenant_a, self.admin_a)
        import_articles(b'h\nC3;RED;S;NIKE;9780201379624\n', self.tenant_b, self.admin_b)
        Article.objects.filter(code='B2').update(is_active=False)

        response = self.client.get(reverse('catalog:article_export', args=['xlsx']), {'status': 'all'})
        rows = list(load_workbook(BytesIO(response.content)).active.values)
        self.assertEqual(rows[0][:7], ('Code', 'Color', 'Size', 'Category', 'Category name', 'Barcode', 'Active'))
        self.assertEqual([row[:7] for row in rows[1:]], [
            ('A1', 'BLACK', 'M', 'NIKE', 'Nike', '4006381333931', 'Yes'),
            ('B2', 'BLACK', 'M', 'NIKE', 'Nike', '5901234123457', 'No'),
        ])
        self.assertEqual(rows[1][7], 'admin')

        response = self.client.get(reverse('catalog:article_export', args=['csv']))
        lines = response.content.decode('utf-8-sig').strip().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[1].startswith('A1;BLACK;M;NIKE;Nike;4006381333931;Yes;admin;'))

    def test_regular_user_cannot_export(self):
        self.client.force_login(self.user_a)
        self.assertEqual(self.client.get(reverse('catalog:article_export', args=['csv'])).status_code, 403)
        self.client.force_login(self.admin_a)
        self.assertEqual(self.client.get(reverse('catalog:article_export', args=['pdf'])).status_code, 404)


class UsedRecordLockTests(CatalogTestCase):
    """Code and unit of a measured element and the code of a measured category cannot be changed."""

    def setUp(self):
        super().setUp()
        self.element = Element.objects.create(tenant=self.tenant_a, code='L1', name='Length', unit='cm',
                                              created_by=self.admin_a)
        self.article = Article.objects.create(tenant=self.tenant_a, code='A1', color='BLACK', size='M',
                                              category=self.category_a, barcode='4006381333931',
                                              created_by=self.admin_a)

    def measure(self):
        measurement = Measurement(tenant=self.tenant_a, article=self.article, employee_number=1,
                                  created_by=self.admin_a)
        measurement.copy_article_data()
        measurement.save()
        value = MeasurementValue(measurement=measurement, element=self.element, value='12.5')
        value.copy_element_data()
        value.save()

    def test_unused_element_can_be_changed(self):
        url = reverse('catalog:element_update', args=[self.element.pk])
        self.client.post(url, {'code': 'L2', 'name': 'Length 2', 'unit': 'mm'})
        self.element.refresh_from_db()
        self.assertEqual((self.element.code, self.element.name, self.element.unit), ('L2', 'Length 2', 'mm'))

    def test_measured_element_keeps_code_and_unit(self):
        self.measure()
        url = reverse('catalog:element_update', args=[self.element.pk])
        response = self.client.get(url)
        self.assertContains(response, 'Cannot be changed because the element has measured values.', count=2)
        self.assertTrue(response.context['form'].fields['code'].disabled)
        # Posted code and unit are ignored, the name is saved
        self.assertRedirects(self.client.post(url, {'code': 'L2', 'name': 'Total length', 'unit': 'mm'}),
                             reverse('catalog:element_list'))
        self.element.refresh_from_db()
        self.assertEqual((self.element.code, self.element.name, self.element.unit), ('L1', 'Total length', 'cm'))

    def test_measured_category_keeps_code(self):
        url = reverse('catalog:category_update', args=[self.category_a.pk])
        self.assertFalse(self.client.get(url).context['form'].fields['code'].disabled)
        self.measure()
        response = self.client.get(url)
        self.assertContains(response, 'The code cannot be changed because the category has measurements.')
        self.client.post(url, {'code': 'ADIDAS', 'name': 'Nike shoes'})
        self.category_a.refresh_from_db()
        self.assertEqual((self.category_a.code, self.category_a.name), ('NIKE', 'Nike shoes'))


class DeleteTests(CatalogTestCase):
    """Deleting records that were never used in measurements; deleted measurements do not count."""

    def setUp(self):
        super().setUp()
        self.element = Element.objects.create(tenant=self.tenant_a, code='L1', name='Length', unit='cm',
                                              created_by=self.admin_a)
        self.other_element = Element.objects.create(tenant=self.tenant_a, code='W1', name='Width', unit='cm',
                                                    created_by=self.admin_a)
        self.article = Article.objects.create(tenant=self.tenant_a, code='A1', color='BLACK', size='M',
                                              category=self.category_a, barcode='4006381333931',
                                              created_by=self.admin_a)

    def measure(self, *elements, deleted=False):
        measurement = Measurement(tenant=self.tenant_a, article=self.article, employee_number=1,
                                  created_by=self.admin_a, deleted_at=timezone.now() if deleted else None)
        measurement.copy_article_data()
        measurement.save()
        for element in elements:
            value = MeasurementValue(measurement=measurement, element=element, value='12.5')
            value.copy_element_data()
            value.save()
        return measurement

    def link(self, category, element, sort_order=10):
        return CategoryElement.objects.create(tenant=self.tenant_a, category=category, element=element,
                                              sort_order=sort_order, created_by=self.admin_a)

    def delete(self, name, record, next_url=''):
        return self.client.post(reverse(f'catalog:{name}_delete', args=[record.pk]), {'next': next_url})

    # Articles

    def test_unused_article_is_deleted(self):
        list_url = reverse('catalog:article_list')
        self.assertContains(self.client.get(list_url), reverse('catalog:article_delete', args=[self.article.pk]))
        response = self.delete('article', self.article, f'{list_url}?q=A1')
        self.assertRedirects(response, f'{list_url}?q=A1')
        self.assertFalse(Article.objects.filter(pk=self.article.pk).exists())

    def test_measured_article_is_not_deleted(self):
        self.measure(self.element)
        self.assertNotContains(self.client.get(reverse('catalog:article_list')),
                               reverse('catalog:article_delete', args=[self.article.pk]))
        response = self.delete('article', self.article)
        self.assertContains(self.client.get(response.url), 'cannot be deleted because it has measurements')
        self.assertTrue(Article.objects.filter(pk=self.article.pk).exists())

    def test_article_with_only_deleted_measurements_is_deleted_with_them(self):
        measurement = self.measure(self.element, deleted=True)
        self.delete('article', self.article)
        self.assertFalse(Article.objects.filter(pk=self.article.pk).exists())
        self.assertFalse(Measurement.objects.filter(pk=measurement.pk).exists())
        self.assertFalse(MeasurementValue.objects.filter(measurement_id=measurement.pk).exists())

    # Elements

    def test_unused_element_is_deleted_with_its_category_links(self):
        self.link(self.category_a, self.element)
        self.assertContains(self.client.get(reverse('catalog:element_list')), 'It is also removed from its categories')
        self.delete('element', self.element)
        self.assertFalse(Element.objects.filter(pk=self.element.pk).exists())
        self.assertFalse(CategoryElement.objects.filter(element_id=self.element.pk).exists())

    def test_measured_element_is_not_deleted(self):
        self.measure(self.element)
        self.assertNotContains(self.client.get(reverse('catalog:element_list')),
                               reverse('catalog:element_delete', args=[self.element.pk]))
        self.delete('element', self.element)
        self.assertTrue(Element.objects.filter(pk=self.element.pk).exists())

    def test_element_values_in_deleted_measurements_are_removed(self):
        only_this = self.measure(self.element, deleted=True)
        with_other = self.measure(self.element, self.other_element, deleted=True)
        self.delete('element', self.element)
        self.assertFalse(Element.objects.filter(pk=self.element.pk).exists())
        # A deleted measurement left without values goes too; the other keeps its other value
        self.assertFalse(Measurement.objects.filter(pk=only_this.pk).exists())
        self.assertEqual([v.element_id for v in with_other.values.all()], [self.other_element.pk])

    # Categories

    def test_unused_category_without_articles_is_deleted_with_its_element_list(self):
        empty = Category.objects.create(tenant=self.tenant_a, code='ADI', name='Adidas', created_by=self.admin_a)
        self.link(empty, self.element)
        response = self.client.get(reverse('catalog:category_list'))
        self.assertContains(response, reverse('catalog:category_delete', args=[empty.pk]))
        # NIKE has an article: no button
        self.assertNotContains(response, reverse('catalog:category_delete', args=[self.category_a.pk]))
        self.delete('category', empty)
        self.assertFalse(Category.objects.filter(pk=empty.pk).exists())
        self.assertTrue(Element.objects.filter(pk=self.element.pk).exists())

    def test_category_with_articles_is_not_deleted(self):
        response = self.delete('category', self.category_a)
        self.assertContains(self.client.get(response.url), 'Delete the articles first')
        self.assertTrue(Category.objects.filter(pk=self.category_a.pk).exists())

    def test_measured_category_is_not_deleted_even_without_articles(self):
        self.measure(self.element)
        # The article moved to another category; its measurements keep the code NIKE
        other = Category.objects.create(tenant=self.tenant_a, code='ADI', name='Adidas', created_by=self.admin_a)
        Article.objects.filter(pk=self.article.pk).update(category=other)
        response = self.delete('category', self.category_a)
        self.assertContains(self.client.get(response.url), 'cannot be deleted because it has measurements')
        self.assertTrue(Category.objects.filter(pk=self.category_a.pk).exists())

    # Access

    def test_regular_user_and_other_tenant_cannot_delete(self):
        self.client.force_login(self.user_a)
        self.assertEqual(self.delete('article', self.article).status_code, 403)
        self.client.force_login(self.admin_b)
        self.assertEqual(self.delete('article', self.article).status_code, 404)
        self.assertEqual(self.delete('category', self.category_a).status_code, 404)
        self.assertTrue(Article.objects.filter(pk=self.article.pk).exists())

    def test_delete_does_not_redirect_to_other_sites(self):
        response = self.delete('element', self.element, 'https://example.com/')
        self.assertRedirects(response, reverse('catalog:element_list'))


class NominalTestCase(CatalogTestCase):
    """Article CL169T 9278 in sizes S, M, L (and colour 0001 in M); the category has elements A01 and L03."""

    def setUp(self):
        super().setUp()
        self.chest = Element.objects.create(tenant=self.tenant_a, code='A01', name='Chest', unit='cm',
                                            created_by=self.admin_a)
        self.length = Element.objects.create(tenant=self.tenant_a, code='L03', name='Length', unit='cm',
                                             created_by=self.admin_a)
        for order, element in enumerate([self.chest, self.length], start=1):
            CategoryElement.objects.create(tenant=self.tenant_a, category=self.category_a, element=element,
                                           sort_order=order * 10, created_by=self.admin_a)
        self.sizes = {
            size: Article.objects.create(tenant=self.tenant_a, code='CL169T', color='9278', size=size,
                                         category=self.category_a, barcode=f'{index:013d}', created_by=self.admin_a)
            for index, size in enumerate(['L', 'S', 'M'], start=1)
        }
        Article.objects.create(tenant=self.tenant_a, code='CL169T', color='0001', size='M',
                               category=self.category_a, barcode='0000000000099', created_by=self.admin_a)
        self.url = f"{reverse('catalog:nominal_edit')}?code=CL169T&color=9278&category={self.category_a.pk}"

    def nominal(self, element, size):
        return ArticleElement.objects.filter(article=self.sizes[size], element=element).first()


class NominalValueTests(NominalTestCase):
    def post(self, **values):
        """Posts the form; keys are '<element code>_<size>', '<element code>_minus' and '<element code>_plus'."""
        elements = {'A01': self.chest, 'L03': self.length}
        data = {}
        for key, value in values.items():
            code, column = key.split('_')
            element = elements[code]
            if column in ('minus', 'plus'):
                data[f'tolerance_{column}_{element.pk}'] = value
            else:
                data[f'nominal_{element.pk}_{self.sizes[column].pk}'] = value
        return self.client.post(self.url, data)

    def test_size_order(self):
        sizes = ['XL', '48', 'M', 'UNI', 'S', '46', 'XXL', 'L', 'XS', '2XL', '100']
        self.assertEqual(sorted(sizes, key=size_sort_key),
                         ['46', '48', '100', 'XS', 'S', 'M', 'L', 'XL', '2XL', 'XXL', 'UNI'])

    def test_list_groups_sizes_of_a_colour(self):
        ArticleElement.objects.create(tenant=self.tenant_a, article=self.sizes['S'], element=self.chest,
                                      nominal_value=42, created_by=self.admin_a)
        response = self.client.get(reverse('catalog:nominal_list'))
        rows = [(row['code'], row['color'], row['size_count'], row['nominal_count'])
                for row in response.context['object_list']]
        self.assertEqual(rows, [('CL169T', '0001', 1, 0), ('CL169T', '9278', 3, 1)])
        # The sizes of each article-colour, in their usual order
        self.assertEqual([row['sizes'] for row in response.context['object_list']], [['M'], ['S', 'M', 'L']])
        self.assertContains(response, '<td>S, M, L</td>', html=True)

    def test_list_search_looks_in_the_code_only(self):
        Article.objects.create(tenant=self.tenant_a, code='UML228K', color='CL16', size='M',
                               category=self.category_a, barcode='0000000000055', created_by=self.admin_a)

        def found(search):
            rows = self.client.get(reverse('catalog:nominal_list'), {'q': search}).context['object_list']
            return [(row['code'], row['color']) for row in rows]

        self.assertEqual(found('cl16'), [('CL169T', '0001'), ('CL169T', '9278')])
        self.assertEqual(found('228'), [('UML228K', 'CL16')])
        # Not by colour
        self.assertEqual(found('9278'), [])

    def test_export_lists_all_active_article_colours(self):
        for size in ('S', 'M', 'L'):
            ArticleElement.objects.create(tenant=self.tenant_a, article=self.sizes[size], element=self.chest,
                                          nominal_value=42, created_by=self.admin_a)
        # Inactive size L: left out, so all remaining sizes have values
        Article.objects.filter(pk=self.sizes['L'].pk).update(is_active=False)
        Article.objects.create(tenant=self.tenant_a, code='UML228K', color='CL16', size='M',
                               category=self.category_a, barcode='0000000000055', created_by=self.admin_a)
        Article.objects.create(tenant=self.tenant_a, code='UML228K', color='CL16', size='S',
                               category=self.category_a, barcode='0000000000056', created_by=self.admin_a)
        ArticleElement.objects.create(tenant=self.tenant_a, article=Article.objects.get(barcode='0000000000056'),
                                      element=self.chest, nominal_value=40, created_by=self.admin_a)
        # An article-colour with only inactive sizes is left out
        Article.objects.create(tenant=self.tenant_a, code='ZZ1', color='X', size='M', is_active=False,
                               category=self.category_a, barcode='0000000000057', created_by=self.admin_a)
        Article.objects.create(tenant=self.tenant_b, code='CL169T', color='OTHER', size='M',
                               category=self.category_b, barcode='0000000000058', created_by=self.admin_b)

        # The list's filters do not apply
        response = self.client.get(reverse('catalog:nominal_export'), {'q': 'UML', 'category': '0'})
        self.assertIn('.xlsx', response['Content-Disposition'])
        rows = list(load_workbook(BytesIO(response.content)).active.values)
        self.assertEqual(rows, [
            ('Code', 'Color', 'Category', 'Sizes', 'Nominal values'),
            ('CL169T', '0001', 'NIKE', 'M', 'None'),
            ('CL169T', '9278', 'NIKE', 'S, M', 'All sizes'),
            ('UML228K', 'CL16', 'NIKE', 'S, M', '1 of 2 sizes'),
        ])

    def test_regular_user_is_denied(self):
        self.client.force_login(self.user_a)
        self.assertEqual(self.client.get(reverse('catalog:nominal_list')).status_code, 403)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.get(reverse('catalog:nominal_export')).status_code, 403)

    def test_other_tenant_does_not_see_the_article_colour(self):
        self.client.force_login(self.admin_b)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(list(self.client.get(reverse('catalog:nominal_list')).context['object_list']), [])

    def test_unknown_article_colour_is_not_found(self):
        url = f"{reverse('catalog:nominal_edit')}?code=NONE&color=9278&category={self.category_a.pk}"
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_page_shows_sizes_in_order(self):
        response = self.client.get(self.url)
        self.assertEqual([article.size for article in response.context['grid'].articles], ['S', 'M', 'L'])

    def test_save_creates_values_with_the_tolerance_for_every_size(self):
        response = self.post(A01_minus='1', A01_plus='1,5', A01_S='42', A01_M='44,0', A01_L='')
        self.assertRedirects(response, reverse('catalog:nominal_list'))
        record = self.nominal(self.chest, 'M')
        self.assertEqual((record.nominal_value, record.tolerance_minus, record.tolerance_plus),
                         (Decimal('44.0'), Decimal('1.0'), Decimal('1.5')))
        self.assertEqual(record.created_by, self.admin_a)
        self.assertEqual(self.nominal(self.chest, 'S').tolerance_plus, Decimal('1.5'))
        self.assertIsNone(self.nominal(self.chest, 'L'))
        self.assertFalse(ArticleElement.objects.filter(element=self.length).exists())

    def test_empty_tolerance_is_zero(self):
        self.post(L03_S='59')
        record = self.nominal(self.length, 'S')
        self.assertEqual((record.tolerance_minus, record.tolerance_plus), (Decimal(0), Decimal(0)))

    def test_change_and_delete(self):
        self.post(A01_minus='1', A01_plus='1', A01_S='42', A01_M='44')
        self.post(A01_minus='1', A01_plus='1', A01_S='42', A01_M='')
        self.assertIsNone(self.nominal(self.chest, 'M'))
        self.assertIsNone(self.nominal(self.chest, 'S').updated_at)
        self.post(A01_minus='0.5', A01_plus='1', A01_S='42')
        record = self.nominal(self.chest, 'S')
        self.assertEqual(record.tolerance_minus, Decimal('0.5'))
        self.assertEqual(record.updated_by, self.admin_a)

    def test_invalid_value_saves_nothing(self):
        response = self.post(A01_minus='1', A01_plus='1', A01_S='42', A01_M='44.25', L03_S='-3')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['grid'].has_errors)
        self.assertContains(response, 'value="44.25"')
        self.assertFalse(ArticleElement.objects.exists())

    def test_values_of_another_colour_are_not_touched(self):
        other = Article.objects.get(color='0001')
        ArticleElement.objects.create(tenant=self.tenant_a, article=other, element=self.chest, nominal_value=40,
                                      created_by=self.admin_a)
        self.post(A01_S='42')
        self.assertEqual(ArticleElement.objects.get(article=other).nominal_value, Decimal(40))

    def test_deleting_the_article_deletes_its_nominal_values(self):
        self.post(A01_S='42')
        self.client.post(reverse('catalog:article_delete', args=[self.sizes['S'].pk]))
        self.assertFalse(Article.objects.filter(pk=self.sizes['S'].pk).exists())
        self.assertFalse(ArticleElement.objects.exists())


class NominalImportTests(NominalTestCase):
    """The file has the sizes S, M, L twice: without tension (columns K-M) and in tension (N-P)."""

    HEADER = ['Ord', 'Fl.', 'Parte', 'PM', 'Descrizione', 'Note', 'Tol-', 'Tol+', 'Kg', 'Ced.',
              'S', 'M', 'L', 'S', 'M', 'L']

    @staticmethod
    def line(code, minus=None, plus=None, plain=(), tension=()):
        """A row of the file: nominal values without tension and/or in tension, for S, M, L."""
        plain = list(plain) + [None] * (3 - len(plain))
        tension = list(tension) + [None] * (3 - len(tension))
        return [10, None, None, code, 'description', None, minus, plus, None, None, *plain, *tension]

    def xlsx(self, *lines, header=None):
        workbook = Workbook()
        for row in [header or self.HEADER, *lines]:
            workbook.active.append(row)
        # Only the first sheet is imported
        workbook.create_sheet('other').append(self.line('L03', 1, 1, plain=[1, 2, 3]))
        content = BytesIO()
        workbook.save(content)
        return content.getvalue()

    def run_import(self, content, name='nominal.xlsx', colours=None, follow=False, **extra):
        keys = [self.sizes['S'].pk] if colours is None else colours
        data = {'file': SimpleUploadedFile(name, content), 'selected': keys, **extra}
        return self.client.post(reverse('catalog:nominal_import'), data, follow=follow)

    def values(self, element):
        """Saved nominal values of the element by size: (nominal, minus, plus)."""
        return {
            record.article.size: (record.nominal_value, record.tolerance_minus, record.tolerance_plus)
            for record in ArticleElement.objects.filter(element=element, article__color='9278')
        }

    def test_import_from_both_sets_of_sizes(self):
        response = self.run_import(self.xlsx(
            self.line('a01', 1, 1.5, plain=[42, 44, 46]),
            self.line('L03', 0.5, 0.5, tension=[59, 61.5, 63]),
        ))
        result = response.context['result']
        self.assertEqual((result.created, result.updated, result.unchanged, result.rejected), (6, 0, 0, []))
        self.assertEqual(self.values(self.chest), {
            'S': (Decimal(42), Decimal(1), Decimal('1.5')),
            'M': (Decimal(44), Decimal(1), Decimal('1.5')),
            'L': (Decimal(46), Decimal(1), Decimal('1.5')),
        })
        self.assertEqual(self.values(self.length)['M'], (Decimal('61.5'), Decimal('0.5'), Decimal('0.5')))
        self.assertEqual(self.nominal(self.chest, 'S').created_by, self.admin_a)
        # The other colour was not selected
        self.assertFalse(ArticleElement.objects.filter(article__color='0001').exists())

    def test_empty_tolerance_is_zero_and_empty_nominal_value_is_skipped(self):
        ArticleElement.objects.create(tenant=self.tenant_a, article=self.sizes['M'], element=self.chest,
                                      nominal_value=40, tolerance_minus=2, tolerance_plus=2, created_by=self.admin_a)
        response = self.run_import(self.xlsx(self.line('A01', plain=[42, None, 46])))
        self.assertEqual(response.context['result'].created, 2)
        self.assertEqual(self.values(self.chest), {
            'S': (Decimal(42), Decimal(0), Decimal(0)),
            'M': (Decimal(40), Decimal(2), Decimal(2)),
            'L': (Decimal(46), Decimal(0), Decimal(0)),
        })

    def test_import_again_updates_changed_values_and_keeps_other_elements(self):
        self.run_import(self.xlsx(self.line('A01', 1, 1, plain=[42, 44, 46]), self.line('L03', 1, 1, plain=[59, 61, 63])))
        response = self.run_import(self.xlsx(self.line('A01', 1, 1, plain=[42, 45, 46])))
        result = response.context['result']
        self.assertEqual((result.created, result.updated, result.unchanged), (0, 1, 2))
        record = self.nominal(self.chest, 'M')
        self.assertEqual(record.nominal_value, Decimal(45))
        self.assertEqual(record.updated_by, self.admin_a)
        self.assertIsNone(self.nominal(self.chest, 'S').updated_at)
        self.assertEqual(len(self.values(self.length)), 3)

    def test_rejected_rows(self):
        response = self.run_import(self.xlsx(
            self.line('A01', 1, 1, plain=[42, 44, 46], tension=[50, 52, 54]),
            self.line('L03', 1, 1, plain=[59, 61.25, 63]),
        ))
        result = response.context['result']
        self.assertEqual(result.created, 0)
        self.assertEqual([row.line for row in result.rejected], [2, 3])
        self.assertContains(response, 'both without tension and in tension')
        self.assertContains(response, '61.25')
        # A rejected element is not reported again as missing
        self.assertEqual(result.colours[0].missing_elements, [])
        self.assertFalse(ArticleElement.objects.exists())

    def test_rows_of_elements_outside_the_categories_are_ignored(self):
        Element.objects.create(tenant=self.tenant_a, code='ZZ', name='Other', unit='cm', created_by=self.admin_a)
        response = self.run_import(self.xlsx(
            self.line('NOPE', 1, 1, plain=[1, 2, 3]),
            self.line(None, 1, 1, plain=[1, 2, 3]),
            # Errors in an ignored row are not reported either
            self.line('ZZ', 1, 1, plain=[1, 2.25, 3], tension=[4, 5, 6]),
            self.line('ZZ', plain=[1]),
            self.line('A01', plain=[42, 44, 46]),
            self.line('L03', plain=[59, 61, 63]),
        ))
        result = response.context['result']
        self.assertEqual((result.created, result.rejected), (6, []))
        self.assertEqual(result.colours[0].missing_elements, [])
        self.assertNotContains(response, 'NOPE')
        self.assertFalse(ArticleElement.objects.filter(element__code='ZZ').exists())

    def test_elements_of_the_category_missing_in_the_file_are_reported(self):
        response = self.run_import(self.xlsx(self.line('A01', plain=[42, 44, 46])))
        result = response.context['result']
        self.assertEqual(result.colours[0].missing_elements, ['L03'])
        self.assertEqual(result.created, 3)
        self.assertContains(response, 'Elements of the category that are not in the file')

    def test_element_without_a_value_for_the_colours_sizes_is_missing(self):
        header = self.HEADER[:10] + ['S', 'M', 'XXL', 'S', 'M', 'XXL']
        response = self.run_import(self.xlsx(self.line('A01', plain=[42, 44]), self.line('L03', plain=[None, None, 70]),
                                             header=header))
        self.assertEqual(response.context['result'].colours[0].missing_elements, ['L03'])

    def test_element_twice_in_the_file_is_rejected(self):
        response = self.run_import(self.xlsx(self.line('A01', plain=[42]), self.line('A01', tension=[43])))
        self.assertEqual(len(response.context['result'].rejected), 2)
        self.assertFalse(ArticleElement.objects.exists())

    def test_element_of_another_selected_category_is_skipped_silently(self):
        other = Element.objects.create(tenant=self.tenant_a, code='ZZ', name='Other', unit='cm', created_by=self.admin_a)
        category = Category.objects.create(tenant=self.tenant_a, code='PANTS', name='Pants', created_by=self.admin_a)
        CategoryElement.objects.create(tenant=self.tenant_a, category=category, element=other, sort_order=10,
                                       created_by=self.admin_a)
        pants = Article.objects.create(tenant=self.tenant_a, code='PT1', color='0002', size='S', category=category,
                                       barcode='0000000000055', created_by=self.admin_a)
        response = self.run_import(self.xlsx(self.line('ZZ', plain=[1, 2, 3]), self.line('A01', plain=[42, 44, 46])),
                                   colours=[self.sizes['S'].pk, pants.pk])
        reports = {report.code: report for report in response.context['result'].colours}
        self.assertEqual((reports['CL169T'].created, reports['CL169T'].missing_elements), (3, ['L03']))
        self.assertEqual((reports['PT1'].created, reports['PT1'].missing_elements), (1, []))
        self.assertEqual(ArticleElement.objects.get(element=other).article, pants)

    def test_sizes_that_do_not_match_are_reported(self):
        Article.objects.create(tenant=self.tenant_a, code='CL169T', color='9278', size='XL',
                               category=self.category_a, barcode='0000000000077', created_by=self.admin_a)
        header = self.HEADER[:10] + ['S', 'M', 46, 'S', 'M', 46]
        response = self.run_import(self.xlsx(self.line('A01', plain=[42, 44, 99]), header=header))
        report = response.context['result'].colours[0]
        self.assertEqual(report.unknown_sizes, ['46'])
        self.assertEqual(report.sizes_not_in_file, ['L', 'XL'])
        self.assertEqual(report.created, 2)

    def test_several_colours(self):
        other = Article.objects.get(color='0001')
        content = self.xlsx(self.line('A01', plain=[42, 44, 46]))
        response = self.run_import(content, colours=[self.sizes['L'].pk, self.sizes['M'].pk, other.pk])
        self.assertEqual([(colour.color, colour.created) for colour in response.context['result'].colours],
                         [('0001', 1), ('9278', 3)])

    def test_csv_file(self):
        rows = [self.HEADER, self.line('A01', '1', '0,5', plain=['42', '44,5', '46'])]
        content = '\r\n'.join(';'.join('' if value is None else str(value) for value in row) for row in rows)
        response = self.run_import(content.encode('utf-8-sig'), name='nominal.csv')
        self.assertEqual(response.context['result'].created, 3)
        self.assertEqual(self.values(self.chest)['M'], (Decimal('44.5'), Decimal(1), Decimal('0.5')))

    def test_nothing_selected_no_file_or_unreadable_file(self):
        list_url = reverse('catalog:nominal_list')
        content = self.xlsx(self.line('A01', plain=[42, 44, 46]))
        response = self.run_import(content, colours=[], follow=True)
        self.assertContains(response, 'Select at least one article-colour.')
        response = self.client.post(reverse('catalog:nominal_import'), {'selected': [self.sizes['S'].pk]}, follow=True)
        self.assertContains(response, 'Choose the file to import.')
        response = self.run_import(b'PK\x03\x04 not a workbook')
        self.assertRedirects(response, list_url)
        response = self.run_import(self.xlsx(header=self.HEADER[:10]), follow=True)
        self.assertContains(response, 'no sizes in the header')
        self.assertFalse(ArticleElement.objects.exists())

    def test_other_tenants_articles_cannot_be_selected(self):
        self.client.force_login(self.admin_b)
        response = self.run_import(self.xlsx(self.line('A01', plain=[42, 44, 46])), follow=True)
        self.assertContains(response, 'Select at least one article-colour.')
        self.assertFalse(ArticleElement.objects.exists())

    def test_regular_user_is_denied(self):
        self.client.force_login(self.user_a)
        response = self.run_import(self.xlsx(self.line('A01', plain=[42, 44, 46])))
        self.assertEqual(response.status_code, 403)


class NominalCopyTests(NominalTestCase):
    """
    Source CL169T 9278 (S, M, L) with values of A01 and L03. Targets: CL169T 0001 (M), CL170 0002 (S, M, XL)
    in the same category, and UML228 0003 (M, L) in category JACK, which measures A01 and B05 only.
    """

    def setUp(self):
        super().setUp()
        for size, chest in [('S', 42), ('M', 44), ('L', 46)]:
            ArticleElement.objects.create(tenant=self.tenant_a, article=self.sizes[size], element=self.chest,
                                          nominal_value=chest, tolerance_minus=1, tolerance_plus=Decimal('1.5'),
                                          created_by=self.admin_a)
        # L03 only for M, with its own tolerance
        ArticleElement.objects.create(tenant=self.tenant_a, article=self.sizes['M'], element=self.length,
                                      nominal_value=70, tolerance_minus=2, tolerance_plus=2, created_by=self.admin_a)
        self.other_colour = Article.objects.get(code='CL169T', color='0001')
        self.cl170 = {size: Article.objects.create(tenant=self.tenant_a, code='CL170', color='0002', size=size,
                                                   category=self.category_a, barcode=f'{index:013d}',
                                                   created_by=self.admin_a)
                      for index, size in enumerate(['S', 'M', 'XL'], start=20)}
        self.jackets = Category.objects.create(tenant=self.tenant_a, code='JACK', name='Jackets', created_by=self.admin_a)
        self.sleeve = Element.objects.create(tenant=self.tenant_a, code='B05', name='Sleeve', unit='cm',
                                             created_by=self.admin_a)
        for order, element in enumerate([self.chest, self.sleeve], start=1):
            CategoryElement.objects.create(tenant=self.tenant_a, category=self.jackets, element=element,
                                           sort_order=order * 10, created_by=self.admin_a)
        self.uml = {size: Article.objects.create(tenant=self.tenant_a, code='UML228', color='0003', size=size,
                                                 category=self.jackets, barcode=f'{index:013d}', created_by=self.admin_a)
                    for index, size in enumerate(['M', 'L'], start=30)}
        self.source = {'code': 'CL169T', 'color': '9278', 'category': self.category_a.pk}

    def data(self, targets, elements=None, **extra):
        return {**self.source, 's': 1, 'selected': [article.pk for article in targets],
                'elements': [element.pk for element in (elements or [self.chest, self.length])], **extra}

    def preview(self, targets, **kwargs):
        return self.client.get(reverse('catalog:nominal_copy_preview'), self.data(targets, **kwargs))

    def run_copy(self, targets, mode='overwrite', fingerprint=None, **kwargs):
        elements = kwargs.pop('elements', None)
        if fingerprint is None:
            fingerprint = self.preview(targets, elements=elements).context['plan'].fingerprint
        data = self.data(targets, elements=elements, mode=mode, fingerprint=fingerprint, **kwargs)
        return self.client.post(reverse('catalog:nominal_copy_run'), data)

    @staticmethod
    def saved(article, element):
        record = ArticleElement.objects.filter(article=article, element=element).first()
        return record and (record.nominal_value, record.tolerance_minus, record.tolerance_plus)

    def test_selection_page(self):
        response = self.client.get(reverse('catalog:nominal_copy'), self.source)
        self.assertEqual([element.code for element in response.context['view'].elements], ['A01', 'L03'])
        self.assertEqual(response.context['source_sizes'], ['S', 'M', 'L'])
        # The first time only the source's category; the source itself is not offered
        rows = {(row['code'], row['color']): row['common'] for row in response.context['rows']}
        self.assertEqual(rows, {('CL169T', '0001'): 1, ('CL170', '0002'): 2})
        response = self.client.get(reverse('catalog:nominal_copy'), {**self.source, 's': 1, 'filter_category': ''})
        self.assertEqual(len(response.context['rows']), 3)

    def test_selection_is_kept_and_same_code_is_added(self):
        response = self.client.get(reverse('catalog:nominal_copy'), {
            **self.source, 's': 1, 'q': 'CL170', 'selected': [self.uml['L'].pk, self.sizes['S'].pk]})
        # The source cannot be a target; a target not shown on the page stays as a hidden input
        self.assertEqual([colour[1] for _key, colour in response.context['hidden_targets']], ['UML228'])
        uml_key = min(article.pk for article in self.uml.values())
        self.assertContains(response, f'name="selected" value="{uml_key}"')
        response = self.client.get(reverse('catalog:nominal_copy'), {**self.source, 's': 1, 'same_code': 1})
        self.assertEqual([(row['code'], row['color'], row['checked']) for row in response.context['rows']],
                         [('CL169T', '0001', True)])

    def test_preview_saves_nothing_and_counts(self):
        ArticleElement.objects.create(tenant=self.tenant_a, article=self.cl170['S'], element=self.chest,
                                      nominal_value=42, tolerance_minus=1, tolerance_plus=Decimal('1.5'),
                                      created_by=self.admin_a)
        ArticleElement.objects.create(tenant=self.tenant_a, article=self.cl170['M'], element=self.chest,
                                      nominal_value=50, created_by=self.admin_a)
        before = ArticleElement.objects.count()
        plan = self.preview([self.cl170['XL'], self.uml['M']]).context['plan']
        self.assertEqual(ArticleElement.objects.count(), before)
        cl170, uml = plan.targets
        self.assertEqual((cl170.code, len(cl170.new), len(cl170.conflicts), cl170.unchanged), ('CL170', 1, 1, 1))
        self.assertEqual(cl170.conflicts[0].old, (Decimal(50), Decimal(0), Decimal(0)))
        self.assertEqual((cl170.missing_sizes, cl170.sizes_without_source), (['L'], ['XL']))
        self.assertEqual((len(uml.new), uml.skipped_elements, uml.missing_sizes), (2, ['L03'], ['S']))
        self.assertEqual((plan.new_count, plan.conflict_count, plan.unchanged_count), (3, 1, 1))

    def test_copy_overwrites_only_after_confirmation(self):
        ArticleElement.objects.create(tenant=self.tenant_a, article=self.cl170['M'], element=self.chest,
                                      nominal_value=50, created_by=self.admin_a)
        # A value of the target that the source does not have stays
        ArticleElement.objects.create(tenant=self.tenant_a, article=self.uml['M'], element=self.sleeve,
                                      nominal_value=60, created_by=self.admin_a)
        before = ArticleElement.objects.count()
        response = self.run_copy([self.cl170['S'], self.uml['L']])
        self.assertEqual(response.status_code, 302)
        self.assertEqual(ArticleElement.objects.count(), before)

        response = self.run_copy([self.cl170['S'], self.uml['L']], confirmed=1)
        self.assertEqual((response.context['created'], response.context['updated']), (4, 1))
        tolerance = (Decimal(1), Decimal('1.5'))
        self.assertEqual(self.saved(self.cl170['S'], self.chest), (Decimal(42), *tolerance))
        self.assertEqual(self.saved(self.cl170['M'], self.chest), (Decimal(44), *tolerance))
        self.assertEqual(self.saved(self.cl170['M'], self.length), (Decimal(70), Decimal(2), Decimal(2)))
        self.assertIsNone(self.saved(self.cl170['XL'], self.chest))
        self.assertEqual(self.saved(self.uml['L'], self.chest), (Decimal(46), *tolerance))
        self.assertIsNone(self.saved(self.uml['M'], self.length))
        self.assertEqual(self.saved(self.uml['M'], self.sleeve)[0], Decimal(60))
        self.assertEqual(ArticleElement.objects.get(article=self.cl170['M'], element=self.chest).updated_by,
                         self.admin_a)

    def test_fill_keeps_existing_values(self):
        ArticleElement.objects.create(tenant=self.tenant_a, article=self.cl170['M'], element=self.chest,
                                      nominal_value=50, created_by=self.admin_a)
        response = self.run_copy([self.cl170['S']], mode='fill')
        self.assertEqual((response.context['created'], response.context['updated'], response.context['kept']),
                         (2, 0, 1))
        self.assertEqual(self.saved(self.cl170['M'], self.chest)[0], Decimal(50))
        self.assertEqual(self.saved(self.cl170['S'], self.chest)[0], Decimal(42))

    def test_only_chosen_elements_are_copied(self):
        response = self.run_copy([self.other_colour], elements=[self.length])
        self.assertEqual(response.context['created'], 1)
        self.assertEqual(self.saved(self.other_colour, self.length)[0], Decimal(70))
        self.assertIsNone(self.saved(self.other_colour, self.chest))

    def test_changed_data_after_preview_copies_nothing(self):
        fingerprint = self.preview([self.other_colour]).context['plan'].fingerprint
        ArticleElement.objects.filter(article=self.sizes['M'], element=self.chest).update(nominal_value=45)
        response = self.run_copy([self.other_colour], fingerprint=fingerprint)
        self.assertEqual(response.status_code, 302)
        self.assertFalse(ArticleElement.objects.filter(article=self.other_colour).exists())

    def test_nothing_selected_other_tenant_and_regular_user(self):
        self.assertEqual(self.preview([]).status_code, 302)
        self.client.force_login(self.admin_b)
        self.assertEqual(self.client.get(reverse('catalog:nominal_copy'), self.source).status_code, 404)
        self.client.force_login(self.user_a)
        self.assertEqual(self.client.get(reverse('catalog:nominal_copy'), self.source).status_code, 403)
