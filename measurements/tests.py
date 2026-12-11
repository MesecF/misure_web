from decimal import Decimal
from io import BytesIO

from django.test import SimpleTestCase, TestCase
from openpyxl import load_workbook
from django.urls import reverse

from accounts.models import Tenant, User
from catalog.models import Article, ArticleElement, Category, CategoryElement, Element

from .entry import Tolerance, barcode_from_epc, parse_employee_number, parse_value
from .models import Measurement, MeasurementValue


class ParseValueTests(SimpleTestCase):
    def test_accepted_values(self):
        cases = {'12': '12.0', '12.5': '12.5', '12,5': '12.5', ' 0 ': '0.0', '12.50': '12.5', '99999999.9': '99999999.9'}
        for text, expected in cases.items():
            self.assertEqual(parse_value(text), (Decimal(expected), None), text)

    def test_empty_value(self):
        self.assertEqual(parse_value('  '), (None, None))

    def test_rejected_values(self):
        for text in ['-1', '12.55', '1.2.3', 'abc', '123456789', '12.', '.5', '4006381333931']:
            value, error = parse_value(text)
            self.assertIsNone(value, text)
            self.assertIsNotNone(error, text)


class BarcodeFromEpcTests(SimpleTestCase):
    def test_sgtin96_with_and_without_prefix(self):
        self.assertEqual(barcode_from_epc('CZEPC3035EBEA084299C80004003D'), ('8059522681992', None))
        self.assertEqual(barcode_from_epc('3035EBEA084299C80004003D'), ('8059522681992', None))
        self.assertEqual(barcode_from_epc('czepc3035ebea084299c80004003d'), ('8059522681992', None))

    def test_other_partitions(self):
        # Partition 5 (7-digit company prefix) and partition 0 (12-digit company prefix)
        self.assertEqual(barcode_from_epc('3034F487B4209C4000003039'), ('4006381333931', None))
        self.assertEqual(barcode_from_epc('3021751F9312440000003039'), ('4006381333931', None))

    def test_ordinary_barcode_is_not_an_epc(self):
        for text in ['4006381333931', '123', 'ABC']:
            self.assertEqual(barcode_from_epc(text), (None, None), text)

    def test_rejected_epc_codes(self):
        cases = {
            'CZEPC3035EBEA084299C8000400': 'is not a valid EPC code',  # too short
            'CZEPC3035EBEA084299C80004003G': 'is not a valid EPC code',  # not hex
            '303DEBEA084299C80004003D': 'is not a valid EPC code',  # partition 7
            '3634F487B4209C4000003039': 'only SGTIN-96',  # other header
            '3034F487B482444000003039': 'does not contain an EAN-13',  # indicator 1 (GTIN-14)
        }
        for code, message in cases.items():
            barcode, error = barcode_from_epc(code)
            self.assertIsNone(barcode, code)
            self.assertIn(message, error, code)


class MeasurementTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant = Tenant.objects.create(code='A', name='Company A')
        cls.other_tenant = Tenant.objects.create(code='B', name='Company B')
        cls.user = User.objects.create_user('operator', tenant=cls.tenant, role='user')
        admin = cls.admin = User.objects.create_user('admin', tenant=cls.tenant, role='admin')
        other_admin = User.objects.create_user('admin', tenant=cls.other_tenant, role='admin')
        cls.category = Category.objects.create(tenant=cls.tenant, code='NIKE', name='Nike', created_by=admin)
        cls.article = Article.objects.create(tenant=cls.tenant, code='A1', color='BLACK', size='M', category=cls.category,
                                             barcode='4006381333931', created_by=admin)
        common = {'tenant': cls.tenant, 'unit': 'cm', 'created_by': admin}
        cls.length = Element.objects.create(code='L', name='Length', **common)
        cls.width = Element.objects.create(code='W', name='Width', **common)
        old = Element.objects.create(code='X', name='Old', is_active=False, **common)
        for sort_order, element in [(20, cls.width), (10, cls.length), (30, old)]:
            CategoryElement.objects.create(tenant=cls.tenant, category=cls.category, element=element,
                                           sort_order=sort_order, created_by=admin)
        other_category = Category.objects.create(tenant=cls.other_tenant, code='NIKE', name='Nike', created_by=other_admin)
        Article.objects.create(tenant=cls.other_tenant, code='B1', color='RED', size='S', category=other_category,
                               barcode='5901234123457', created_by=other_admin)

    def setUp(self):
        self.client.force_login(self.user)

    def panel(self, barcode, employee_number='123'):
        return self.client.get(reverse('measurements:article_panel'),
                               {'employee_number': employee_number, 'barcode': barcode})

    def save(self, values, barcode='4006381333931', employee_number='123'):
        data = {'employee_number': employee_number, 'barcode': barcode}
        data.update({f'element_{element.pk}': value for element, value in values.items()})
        return self.client.post(reverse('measurements:entry'), data)

    def set_nominal(self, element, nominal, minus, plus):
        return ArticleElement.objects.create(
            tenant=self.tenant, article=self.article, element=element, created_by=self.admin,
            nominal_value=Decimal(nominal), tolerance_minus=Decimal(minus), tolerance_plus=Decimal(plus))


class MeasurementEntryTests(MeasurementTestCase):
    def test_entry_page_is_available_to_regular_user(self):
        response = self.client.get(reverse('measurements:entry'))
        self.assertEqual(response.status_code, 200)

    def test_scanned_barcode_shows_active_elements_in_order(self):
        response = self.panel('4006381333931')
        self.assertEqual(response.context['form'].elements, [self.length, self.width])
        self.assertContains(response, 'Length')
        self.assertNotContains(response, 'Old')

    def test_panel_has_element_codes_and_names_for_the_switch(self):
        response = self.panel('4006381333931')
        self.assertContains(response, '<span class="element-code">L</span><span class="element-name">Length</span>',
                            html=False)
        self.assertContains(response, 'data-code="L" data-name="Length"')
        self.assertContains(self.client.get(reverse('measurements:entry')), 'class="show-element-codes"')

    def test_unknown_barcode_and_other_tenants_article(self):
        self.assertContains(self.panel('9780201379624'), 'No article with barcode 9780201379624.')
        self.assertContains(self.panel('5901234123457'), 'No article with barcode 5901234123457.')

    def test_scanned_epc_loads_the_article(self):
        response = self.panel('CZEPC3034F487B4209C4000003039')
        self.assertContains(response, 'data-code="L" data-name="Length"')

    def test_epc_errors(self):
        self.assertContains(self.panel('CZEPC3035EBEA084299C80004003D'), 'No article with barcode 8059522681992.')
        self.assertContains(self.panel('CZEPC123'), 'CZEPC123 is not a valid EPC code.')

    def test_inactive_article_and_category_are_refused(self):
        Article.objects.filter(pk=self.article.pk).update(is_active=False)
        self.assertContains(self.panel('4006381333931'), 'is inactive')
        Article.objects.filter(pk=self.article.pk).update(is_active=True)
        Category.objects.filter(pk=self.category.pk).update(is_active=False)
        self.assertContains(self.panel('4006381333931'), 'Category NIKE is inactive.')

    def test_category_without_elements(self):
        CategoryElement.objects.filter(category=self.category).delete()
        self.assertContains(self.panel('4006381333931'), 'No elements are defined for category NIKE.')

    def test_employee_number_is_required_and_remembered(self):
        response = self.panel('4006381333931', employee_number='')
        self.assertContains(response, 'Enter the employee number.')
        self.assertContains(response, 'data-focus="employee_number"')
        self.assertContains(self.panel('4006381333931', employee_number='-5'), 'must be a positive whole number')
        self.panel('4006381333931', employee_number='4711')
        self.assertContains(self.client.get(reverse('measurements:entry')), 'value="4711"')

    def test_save_measurement_with_snapshot(self):
        response = self.save({self.length: '12,5', self.width: ''}, employee_number='4711')
        self.assertContains(response, 'Measurement saved at')
        measurement = Measurement.objects.get()
        self.assertEqual((measurement.employee_number, measurement.created_by, measurement.tenant),
                         (4711, self.user, self.tenant))
        self.assertEqual((measurement.article_code, measurement.article_color, measurement.article_size,
                          measurement.article_barcode, measurement.category_code, measurement.category_name),
                         ('A1', 'BLACK', 'M', '4006381333931', 'NIKE', 'Nike'))
        value = measurement.values.get()
        self.assertEqual((value.element, value.value, value.element_name, value.element_unit),
                         (self.length, Decimal('12.5'), 'Length', 'cm'))

    def test_tolerance_limits_are_included(self):
        tolerance = Tolerance(Decimal('52.0'), Decimal('1.0'), Decimal('2.5'))
        self.assertEqual((tolerance.low, tolerance.high), (Decimal('51.0'), Decimal('54.5')))
        for value, inside in [('50.9', False), ('51.0', True), ('52.0', True), ('54.5', True), ('54.6', False)]:
            self.assertEqual(tolerance.contains(Decimal(value)), inside, value)

    def test_panel_shows_nominal_value_and_tolerance(self):
        self.set_nominal(self.length, '52.0', '1.0', '2.5')
        response = self.panel('4006381333931')
        self.assertContains(response, '<div class="element-nominal fw-semibold" title="Nominal value">52.0</div>',
                            html=True)
        self.assertContains(response, '−1.0 / +2.5')
        self.assertContains(response, 'data-low="51.0" data-high="54.5"')
        # Width has no nominal value: its rows are empty and the field has no range
        self.assertContains(response, 'data-low=', count=1)
        self.assertContains(response, 'class="element-nominal', count=2)

    def test_panel_without_nominal_values_has_no_extra_rows(self):
        response = self.panel('4006381333931')
        self.assertNotContains(response, 'element-nominal')
        self.assertNotContains(response, 'data-low')

    def test_range_is_written_with_a_decimal_point_in_every_language(self):
        self.set_nominal(self.length, '52.0', '1.5', '2.5')
        self.client.cookies['django_language'] = 'hr'
        response = self.panel('4006381333931')
        self.assertContains(response, 'data-low="50.5" data-high="54.5"')
        self.assertContains(response, '−1,5 / +2,5')

    def test_save_copies_nominal_value_and_tolerance(self):
        self.set_nominal(self.length, '52.0', '1.0', '2.5')
        # Out of tolerance: saved all the same
        response = self.save({self.length: '60', self.width: '30'})
        self.assertContains(response, 'Measurement saved at')
        values = {value.element: value for value in Measurement.objects.get().values.all()}
        length = values[self.length]
        self.assertEqual((length.value, length.nominal_value, length.tolerance_minus, length.tolerance_plus),
                         (Decimal('60.0'), Decimal('52.0'), Decimal('1.0'), Decimal('2.5')))
        width = values[self.width]
        self.assertEqual((width.nominal_value, width.tolerance_minus, width.tolerance_plus), (None, None, None))
        # The next measurement of the article shows the nominal value again
        self.assertContains(response, 'data-low="51.0"')

    def test_changed_nominal_value_does_not_change_saved_measurements(self):
        record = self.set_nominal(self.length, '52.0', '1.0', '1.0')
        self.save({self.length: '52'})
        record.nominal_value = Decimal('55.0')
        record.save()
        self.save({self.length: '52'})
        saved = [value.nominal_value for value in MeasurementValue.objects.order_by('measurement__measured_at')]
        self.assertEqual(saved, [Decimal('52.0'), Decimal('55.0')])

    def test_after_saving_a_new_empty_form_for_same_article_is_shown(self):
        response = self.save({self.length: '12.5'})
        self.assertEqual(response.context['article'], self.article)
        self.assertEqual(response.context['form'].raw, {})
        self.assertEqual(len(response.context['todays_measurements']), 1)

    def test_at_least_one_value_is_required(self):
        response = self.save({self.length: '', self.width: ' '})
        self.assertContains(response, 'Enter at least one value.')
        self.assertFalse(Measurement.objects.exists())

    def test_invalid_value_keeps_entered_values(self):
        response = self.save({self.length: '12.5', self.width: '-3'})
        self.assertContains(response, 'at most one decimal place')
        self.assertContains(response, 'value="12.5"')
        self.assertFalse(Measurement.objects.exists())

    def test_several_measurements_of_same_article_today(self):
        self.save({self.length: '12.5'})
        response = self.save({self.width: '7'})
        self.assertEqual(Measurement.objects.count(), 2)
        rows = [m.element_values for m in response.context['todays_measurements']]
        self.assertEqual(rows, [[None, Decimal('7.0')], [Decimal('12.5'), None]])

    def test_deleted_measurements_are_not_listed(self):
        self.save({self.length: '12.5'})
        Measurement.objects.update(deleted_at='2026-01-01T00:00Z')
        self.assertEqual(self.panel('4006381333931').context['todays_measurements'], [])


class MeasurementListTests(MeasurementTestCase):
    def setUp(self):
        super().setUp()
        self.save({self.length: '12.5', self.width: '7'}, employee_number='111')
        self.save({self.length: '13'}, employee_number='222')
        self.first, self.second = Measurement.objects.order_by('measured_at')
        self.url = reverse('measurements:list')

    def listed(self, **params):
        response = self.client.get(self.url, params)
        return [m.employee_number for m in response.context['page_obj']]

    def test_list_defaults_to_today_and_all_categories(self):
        response = self.client.get(self.url)
        self.assertTrue(response.context['filter'].all_categories)
        self.assertEqual(response.context['columns'], [self.length, self.width])
        rows = [m.element_values for m in response.context['page_obj']]
        self.assertEqual(rows, [[Decimal('13.0'), None], [Decimal('12.5'), Decimal('7.0')]])
        # One category; an unknown one shows all
        response = self.client.get(self.url, {'category': self.category.pk})
        self.assertEqual(response.context['filter'].category, self.category)
        self.assertTrue(self.client.get(self.url, {'category': '999'}).context['filter'].all_categories)

    def test_dates_in_wrong_order_are_swapped(self):
        response = self.client.get(self.url, {'date_from': '2026-10-31', 'date_to': '2026-10-01'})
        measurement_filter = response.context['filter']
        self.assertEqual((str(measurement_filter.date_from), str(measurement_filter.date_to)),
                         ('2026-10-01', '2026-10-31'))

    def test_filters(self):
        self.assertEqual(self.listed(employee='111'), [111])
        self.assertEqual(self.listed(q='4006381'), [222, 111])
        self.assertEqual(self.listed(q='nothing'), [])
        self.assertEqual(self.listed(color='black', size='m'), [222, 111])
        self.assertEqual(self.listed(date_from='2020-01-01', date_to='2020-01-02'), [])

    def test_all_categories(self):
        Measurement.objects.filter(pk=self.second.pk).update(category_code='OTHER')
        self.assertEqual(self.listed(category=self.category.pk), [111])
        response = self.client.get(self.url, {'category': 'all'})
        self.assertTrue(response.context['filter'].all_categories)
        self.assertEqual([m.employee_number for m in response.context['page_obj']], [222, 111])
        self.assertContains(response, '<td>OTHER</td>')
        # Only elements that have values
        Measurement.objects.filter(pk=self.first.pk).update(deleted_at='2026-01-01T00:00Z')
        self.assertEqual(self.client.get(self.url, {'category': 'all'}).context['columns'], [self.length])
        response = self.client.get(reverse('measurements:export', args=['csv']), {'category': 'all'})
        self.assertIn('measurements_all_', response['Content-Disposition'])

    def test_removed_element_with_values_is_still_shown(self):
        CategoryElement.objects.filter(element=self.width).delete()
        params = {'category': self.category.pk}
        self.assertEqual(self.client.get(self.url, params).context['columns'], [self.length, self.width])
        Measurement.objects.filter(pk=self.first.pk).update(deleted_at='2026-01-01T00:00Z')
        self.assertEqual(self.client.get(self.url, params).context['columns'], [self.length])

    def test_superscript_digits_are_not_numbers(self):
        self.assertEqual(self.listed(employee='\u00b2'), [])
        self.assertEqual(parse_employee_number('\u00b2')[0], None)

    def test_regular_user_does_not_see_deleted_measurement(self):
        Measurement.objects.filter(pk=self.first.pk).update(deleted_at='2026-01-01T00:00Z')
        detail = reverse('measurements:detail', args=[self.first.pk])
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(detail).status_code, 200)

    def test_detail_shows_values_in_category_order(self):
        CategoryElement.objects.filter(element=self.length).update(sort_order=99)
        response = self.client.get(reverse('measurements:detail', args=[self.first.pk]))
        self.assertEqual([value.element_code for value in response.context['values']], ['W', 'L'])

    def test_xlsx_text_starting_with_equals_is_not_a_formula(self):
        Measurement.objects.filter(pk=self.first.pk).update(article_color='=1+1')
        self.length.name = '=SUM(A1)'
        self.length.save()
        response = self.client.get(reverse('measurements:export', args=['xlsx']), {'labels': 'names'})
        sheet = load_workbook(BytesIO(response.content)).active
        rows = list(sheet.values)
        self.assertEqual(rows[0][8], '=SUM(A1) (cm)')
        self.assertEqual(rows[2][3], '=1+1')
        self.assertEqual({sheet['H1'].data_type, sheet['D3'].data_type}, {'s'})

    def test_other_tenant_sees_nothing(self):
        other_user = User.objects.create_user('operator', tenant=self.other_tenant, role='user')
        self.client.force_login(other_user)
        self.assertEqual(self.listed(), [])

    def test_regular_user_can_view_but_not_edit_or_delete(self):
        detail = reverse('measurements:detail', args=[self.first.pk])
        self.assertEqual(self.client.get(detail).status_code, 200)
        self.assertEqual(self.client.post(detail, {'employee_number': '9'}).status_code, 403)
        self.assertEqual(self.client.post(reverse('measurements:delete', args=[self.first.pk])).status_code, 403)

    def test_admin_corrects_values_and_employee(self):
        self.client.force_login(self.admin)
        detail = reverse('measurements:detail', args=[self.first.pk])
        response = self.client.post(detail, {
            'employee_number': '333',
            f'element_{self.length.pk}': '12,7',
            f'element_{self.width.pk}': '',
            'next': self.url,
        })
        self.assertRedirects(response, self.url)
        self.first.refresh_from_db()
        self.assertEqual((self.first.employee_number, self.first.updated_by), (333, self.admin))
        self.assertEqual(list(self.first.values.values_list('element__code', 'value')), [('L', Decimal('12.7'))])

    def test_saving_without_changes_is_not_recorded(self):
        self.client.force_login(self.admin)
        detail = reverse('measurements:detail', args=[self.second.pk])
        self.client.post(detail, {'employee_number': '222', f'element_{self.length.pk}': '13.0'})
        self.second.refresh_from_db()
        self.assertIsNone(self.second.updated_at)

    def test_correction_requires_at_least_one_value(self):
        self.client.force_login(self.admin)
        detail = reverse('measurements:detail', args=[self.second.pk])
        response = self.client.post(detail, {'employee_number': '222', f'element_{self.length.pk}': ''})
        self.assertContains(response, 'Enter at least one value.')

    def test_delete_and_restore(self):
        self.client.force_login(self.admin)
        self.client.post(reverse('measurements:delete', args=[self.first.pk]))
        self.first.refresh_from_db()
        self.assertEqual(self.first.deleted_by, self.admin)
        self.assertEqual(self.listed(), [222])
        self.assertEqual(self.listed(deleted='1'), [222, 111])
        self.client.post(reverse('measurements:restore', args=[self.first.pk]))
        self.assertEqual(self.listed(), [222, 111])

    def test_regular_user_cannot_see_deleted(self):
        Measurement.objects.filter(pk=self.first.pk).update(deleted_at='2026-01-01T00:00Z')
        self.assertEqual(self.listed(deleted='1'), [222])

    def test_export_xlsx(self):
        response = self.client.get(reverse('measurements:export', args=['xlsx']), {'category': self.category.pk})
        self.assertEqual(response.status_code, 200)
        sheet = load_workbook(BytesIO(response.content)).active
        rows = list(sheet.values)
        self.assertEqual(rows[0][8:10], ('L (cm)', 'W (cm)'))
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[2][1], 111)
        self.assertEqual(rows[2][8:10], (12.5, 7))
        # After the elements: note, MES reference, entered by
        self.assertEqual(rows[0][10:13], ('Note', 'MES reference', 'Entered by'))
        self.assertEqual(rows[2][10:13], (None, None, 'operator'))
        self.assertFalse(sheet.sheet_view.rightToLeft)

    def test_export_xlsx_in_arabic_is_right_to_left(self):
        self.client.cookies['django_language'] = 'ar'
        response = self.client.get(reverse('measurements:export', args=['xlsx']), {'category': self.category.pk})
        sheet = load_workbook(BytesIO(response.content)).active
        self.assertTrue(sheet.sheet_view.rightToLeft)
        self.assertEqual(sheet.freeze_panes, 'A2')
        self.assertEqual(next(sheet.values)[0], 'وقت القياس')

    def test_export_of_too_long_range_returns_to_list_with_message(self):
        params = {'date_from': '2025-01-01', 'date_to': '2026-01-02', 'labels': 'names'}
        response = self.client.get(reverse('measurements:export', args=['csv']), params, follow=True)
        self.assertRedirects(response, f"{self.url}?date_from=2025-01-01&date_to=2026-01-02")
        self.assertContains(response, 'An export can cover at most 366 days.')
        # One year is fine
        params['date_to'] = '2025-12-31'
        self.assertEqual(self.client.get(reverse('measurements:export', args=['csv']), params)['Content-Type'],
                         'text/csv; charset=utf-8')

    def test_export_csv(self):
        response = self.client.get(reverse('measurements:export', args=['csv']))
        text = response.content.decode('utf-8-sig')
        lines = text.strip().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertIn(';12,5;7,0;', lines[2])
        self.assertIn(';L (cm);W (cm);', lines[0])

    def test_export_with_element_names(self):
        params = {'category': self.category.pk, 'labels': 'names'}
        text = self.client.get(reverse('measurements:export', args=['csv']), params).content.decode('utf-8-sig')
        self.assertIn(';Length (cm);Width (cm);', text.splitlines()[0])
        response = self.client.get(reverse('measurements:export', args=['xlsx']), params)
        header = next(load_workbook(BytesIO(response.content)).active.values)
        self.assertEqual(header[8:10], ('Length (cm)', 'Width (cm)'))

    def test_unknown_export_format(self):
        self.assertEqual(self.client.get(reverse('measurements:export', args=['pdf'])).status_code, 404)


class NoteTests(MeasurementTestCase):
    def save_with_note(self, note, **values):
        data = {'employee_number': '123', 'barcode': '4006381333931', 'note': note,
                f'element_{self.length.pk}': values.get('length', '12.5')}
        return self.client.post(reverse('measurements:entry'), data)

    def test_note_is_saved_and_the_next_measurement_starts_without_it(self):
        response = self.save_with_note('  seam   is twisted ')
        measurement = Measurement.objects.get()
        self.assertEqual((measurement.note, measurement.mes_reference), ('seam is twisted', ''))
        self.assertContains(response, 'id="note" name="note" value=""')
        # Shown with today's measurements
        self.assertContains(response, '<td>seam is twisted</td>', html=True)

    def test_measurement_without_note(self):
        response = self.save({self.length: '12.5'})
        self.assertEqual(Measurement.objects.get().note, '')
        self.assertNotContains(response, '<th>Note</th>', html=True)

    def test_note_alone_is_not_a_measurement(self):
        response = self.save_with_note('only a note', length='')
        self.assertContains(response, 'Enter at least one value.')
        self.assertContains(response, 'value="only a note"')
        self.assertFalse(Measurement.objects.exists())

    def test_too_long_note_is_refused_and_values_are_kept(self):
        response = self.save_with_note('x' * 201)
        self.assertContains(response, 'The note can have at most 200 characters.')
        self.assertContains(response, 'value="12.5"')
        self.assertFalse(Measurement.objects.exists())

    def test_note_in_list_detail_and_export(self):
        self.save_with_note('seam is twisted')
        measurement = Measurement.objects.get()
        Measurement.objects.filter(pk=measurement.pk).update(mes_reference='WO-77')
        self.assertContains(self.client.get(reverse('measurements:list')), '<td>seam is twisted</td>',
                            html=True)
        response = self.client.get(reverse('measurements:detail', args=[measurement.pk]))
        self.assertContains(response, 'seam is twisted')
        self.assertContains(response, 'WO-77')
        response = self.client.get(reverse('measurements:export', args=['xlsx']))
        header, row = list(load_workbook(BytesIO(response.content)).active.values)
        self.assertEqual(dict(zip(header, row))['Note'], 'seam is twisted')
        self.assertEqual(dict(zip(header, row))['MES reference'], 'WO-77')

    def test_admin_corrects_the_note(self):
        self.save_with_note('seam is twisted')
        measurement = Measurement.objects.get()
        self.client.force_login(self.admin)
        detail = reverse('measurements:detail', args=[measurement.pk])
        self.assertContains(self.client.get(detail), 'value="seam is twisted"')
        self.client.post(detail, {'employee_number': '123', f'element_{self.length.pk}': '12.5', 'note': 'checked'})
        measurement.refresh_from_db()
        self.assertEqual((measurement.note, measurement.updated_by), ('checked', self.admin))
        # The same note again is not a correction
        Measurement.objects.filter(pk=measurement.pk).update(updated_at=None, updated_by=None)
        self.client.post(detail, {'employee_number': '123', f'element_{self.length.pk}': '12.5', 'note': 'checked'})
        measurement.refresh_from_db()
        self.assertIsNone(measurement.updated_at)


class SavedToleranceTests(MeasurementTestCase):
    """Length has the nominal value 52.0 -1.0 +2.5; width has none."""

    def setUp(self):
        super().setUp()
        self.nominal = self.set_nominal(self.length, '52.0', '1.0', '2.5')

    def detail(self, measurement):
        return reverse('measurements:detail', args=[measurement.pk])

    def test_todays_measurements_are_coloured(self):
        self.save({self.length: '53', self.width: '30'})
        response = self.save({self.length: '60'})
        self.assertContains(response, '<td class="text-end tolerance-in">53.0</td>', html=True)
        self.assertContains(response, '<td class="text-end tolerance-out">60.0</td>', html=True)
        # Width was measured without a nominal value
        self.assertContains(response, '<td class="text-end">30.0</td>', html=True)

    def test_colour_follows_the_saved_nominal_value_not_the_current_one(self):
        self.save({self.length: '53'})
        self.nominal.nominal_value = Decimal('80.0')
        self.nominal.save()
        response = self.panel('4006381333931')
        self.assertContains(response, '<td class="text-end tolerance-in">53.0</td>', html=True)

    def test_detail_shows_nominal_value_and_tolerance(self):
        self.save({self.length: '60', self.width: '30'})
        response = self.client.get(self.detail(Measurement.objects.get()))
        self.assertContains(response, '<td class="text-end tolerance-out">60.0 cm</td>', html=True)
        self.assertContains(response, '<td class="text-end">52.0</td>', html=True)
        self.assertContains(response, '−1.0 / +2.5')
        self.assertContains(response, '<td class="text-end">30.0 cm</td>', html=True)

    def test_detail_without_nominal_values_has_no_extra_columns(self):
        self.nominal.delete()
        self.save({self.length: '60'})
        response = self.client.get(self.detail(Measurement.objects.get()))
        self.assertNotContains(response, 'Nominal value')
        self.assertNotContains(response, 'tolerance-')

    def test_correction_form_uses_saved_tolerance_and_current_one_for_empty_elements(self):
        self.save({self.length: '53'})
        self.nominal.nominal_value = Decimal('80.0')
        self.nominal.save()
        self.set_nominal(self.width, '30.0', '0.5', '0.5')
        self.client.force_login(self.admin)
        response = self.client.get(self.detail(Measurement.objects.get()))
        # Length: as measured; width has no value yet: the current nominal value
        self.assertContains(response, 'data-low="51.0" data-high="54.5"')
        self.assertContains(response, 'data-low="29.5" data-high="30.5"')

    def test_correction_keeps_the_tolerance_of_a_changed_value_and_adds_the_current_one_to_a_new_value(self):
        self.save({self.length: '53'})
        measurement = Measurement.objects.get()
        self.nominal.nominal_value = Decimal('80.0')
        self.nominal.save()
        self.set_nominal(self.width, '30.0', '0.5', '0.5')
        self.client.force_login(self.admin)
        self.client.post(self.detail(measurement), {
            'employee_number': '123', f'element_{self.length.pk}': '60', f'element_{self.width.pk}': '30',
        })
        values = {value.element: value for value in measurement.values.all()}
        length, width = values[self.length], values[self.width]
        self.assertEqual((length.value, length.nominal_value, length.tolerance_status),
                         (Decimal('60.0'), Decimal('52.0'), 'out'))
        self.assertEqual((width.nominal_value, width.tolerance_minus, width.tolerance_plus, width.tolerance_status),
                         (Decimal('30.0'), Decimal('0.5'), Decimal('0.5'), 'in'))

    def test_value_measured_without_nominal_value_stays_without_it_when_corrected(self):
        self.save({self.width: '30'})
        measurement = Measurement.objects.get()
        self.set_nominal(self.width, '30.0', '0.5', '0.5')
        self.client.force_login(self.admin)
        self.client.post(self.detail(measurement), {'employee_number': '123', f'element_{self.width.pk}': '31'})
        value = measurement.values.get()
        self.assertEqual((value.value, value.nominal_value, value.tolerance_status), (Decimal('31.0'), None, ''))


class OutOfToleranceListTests(MeasurementTestCase):
    """Length has the nominal value 52.0 -1.0 +2.5; width has none."""

    def setUp(self):
        super().setUp()
        self.set_nominal(self.length, '52.0', '1.0', '2.5')
        self.save({self.length: '53', self.width: '30'}, employee_number='1')
        self.save({self.length: '60', self.width: '30'}, employee_number='2')
        self.save({self.width: '30'}, employee_number='3')
        self.url = reverse('measurements:list')

    def test_column_counts_values_out_of_tolerance(self):
        response = self.client.get(self.url)
        counts = {m.employee_number: m.out_of_tolerance for m in response.context['page_obj']}
        # 3 has no value measured against a nominal value
        self.assertEqual(counts, {1: 0, 2: 1, 3: None})
        self.assertContains(response, '<span class="badge text-bg-danger">1</span>', html=True)
        self.assertContains(response, '<span class="badge text-bg-success">0</span>', html=True)
        self.assertContains(response, '<td class="text-end tolerance-out">60.0</td>', html=True)
        self.assertContains(response, '<td class="text-end tolerance-in">53.0</td>', html=True)
        self.assertContains(response, '<td class="text-end">30.0</td>', html=True)

    def test_filter_shows_only_measurements_out_of_tolerance(self):
        response = self.client.get(self.url, {'out_of_tolerance': '1'})
        self.assertEqual([m.employee_number for m in response.context['page_obj']], [2])

    def test_limits_are_within_tolerance(self):
        Measurement.objects.all().delete()
        self.save({self.length: '51'}, employee_number='4')
        self.save({self.length: '54.5'}, employee_number='5')
        self.save({self.length: '54.6'}, employee_number='6')
        response = self.client.get(self.url, {'out_of_tolerance': '1'})
        self.assertEqual([m.employee_number for m in response.context['page_obj']], [6])

    def test_xlsx_colours_and_count(self):
        response = self.client.get(reverse('measurements:export', args=['xlsx']),
                                   {'category': self.category.pk})
        sheet = load_workbook(BytesIO(response.content)).active
        header = [cell.value for cell in sheet[1]]
        self.assertEqual(header[7:10], ['Out of tolerance', 'L (cm)', 'W (cm)'])
        rows = {row[1].value: row for row in sheet.iter_rows(min_row=2)}
        self.assertEqual([rows[number][7].value for number in (1, 2, 3)], [0, 1, None])
        self.assertEqual(rows[1][8].fill.fgColor.rgb, '00C6EFCE')
        self.assertEqual(rows[2][8].fill.fgColor.rgb, '00FFC7CE')
        self.assertEqual(rows[2][8].value, 60)
        # Width was measured without a nominal value: no colour
        self.assertIsNone(rows[2][9].fill.fill_type)

    def test_csv_has_the_count_and_plain_values(self):
        response = self.client.get(reverse('measurements:export', args=['csv']), {'out_of_tolerance': '1'})
        lines = response.content.decode('utf-8-sig').strip().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn(';Out of tolerance;', lines[0])
        self.assertIn(';1;60,0;30,0;', lines[1])
