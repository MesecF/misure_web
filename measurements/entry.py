"""Measurement entry: looking up the scanned article, validating the entered values and saving."""

import re
from dataclasses import dataclass, field
from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from catalog.models import Article, ArticleElement, CategoryElement
from catalog.validators import ean13_check_digit

from .models import Measurement, MeasurementValue, Tolerance

MAX_EMPLOYEE_NUMBER = 2147483647

# EPC from a DataMatrix code: optional prefix, then 96 bits as 24 hex characters
EPC_PREFIX = 'CZEPC'
EPC_PATTERN = re.compile(r'^[0-9A-F]{24}$')
SGTIN96_HEADER = 0x30
# SGTIN-96 partition: (bits, digits) of the company prefix; the item reference
# has the rest of the 44 bits and of the 13 digits
SGTIN96_PARTITIONS = {
    0: (40, 12), 1: (37, 11), 2: (34, 10), 3: (30, 9), 4: (27, 8), 5: (24, 7), 6: (20, 6),
}

# Up to 8 digits before the decimal point and one after; extra trailing zeros
# (e.g. "12.50" from a measuring device) are accepted
VALUE_PATTERN = re.compile(r'^(\d{1,8})(?:\.(\d)0*)?$')


def parse_employee_number(text):
    """Returns (number, error)."""
    text = (text or '').strip()
    if not text:
        return None, _('Enter the employee number.')
    # isascii: isdigit alone also accepts characters such as "²", which int() cannot convert
    if not (text.isascii() and text.isdigit()) or not 0 < int(text) <= MAX_EMPLOYEE_NUMBER:
        return None, _('The employee number must be a positive whole number.')
    return int(text), None


def barcode_from_epc(code):
    """
    Returns (barcode, error) for an EPC read from a DataMatrix code, e.g.
    "CZEPC3035EBEA084299C80004003D" or the same without the "CZEPC" prefix.
    Returns (None, None) when the text is not an EPC (then it is an ordinary barcode).

    Only SGTIN-96 (GS1 EPC Tag Data Standard): 8 bits header (0x30), 3 bits filter,
    3 bits partition, company prefix and item reference (44 bits together, split by the
    partition), 38 bits serial number. GTIN-14 = indicator (first digit of the item
    reference) + company prefix + rest of the item reference + check digit; with
    indicator 0 it is the EAN-13 without the leading zero. The serial number is not used.
    """
    text = code.upper()
    has_prefix = text.startswith(EPC_PREFIX)
    if has_prefix:
        text = text[len(EPC_PREFIX):]
    if not EPC_PATTERN.match(text):
        if has_prefix:
            return None, _('%(code)s is not a valid EPC code.') % {'code': code}
        return None, None
    value = int(text, 16)
    if value >> 88 != SGTIN96_HEADER:
        return None, _('EPC code %(code)s is not supported (only SGTIN-96).') % {'code': code}
    partition = (value >> 82) & 0b111
    if partition not in SGTIN96_PARTITIONS:
        return None, _('%(code)s is not a valid EPC code.') % {'code': code}
    company_bits, company_digits = SGTIN96_PARTITIONS[partition]
    item_bits = 44 - company_bits
    item_digits = 13 - company_digits
    gtin_bits = (value >> 38) & ((1 << 44) - 1)
    company = str(gtin_bits >> item_bits).zfill(company_digits)
    item = str(gtin_bits & ((1 << item_bits) - 1)).zfill(item_digits)
    if len(company) != company_digits or len(item) != item_digits:
        return None, _('%(code)s is not a valid EPC code.') % {'code': code}
    if item[0] != '0':
        return None, _('EPC code %(code)s does not contain an EAN-13 barcode.') % {'code': code}
    first12 = company + item[1:]
    return first12 + str(ean13_check_digit(first12)), None


def find_article(tenant, barcode):
    """Returns (article, error) for a scanned barcode or EPC (see barcode_from_epc)."""
    barcode = (barcode or '').strip()
    if not barcode:
        return None, _('Scan the article barcode.')
    epc_barcode, error = barcode_from_epc(barcode)
    if error:
        return None, error
    if epc_barcode:
        barcode = epc_barcode
    article = Article.objects.select_related('category').filter(tenant=tenant, barcode=barcode).first()
    if article is None:
        return None, _('No article with barcode %(barcode)s.') % {'barcode': barcode}
    if not article.is_active:
        return None, _('Article %(article)s is inactive.') % {'article': article}
    if not article.category.is_active:
        return None, _('Category %(category)s is inactive.') % {'category': article.category.code}
    return article, None


def elements_for(article):
    return CategoryElement.active_elements(article.category)


def parse_value(text):
    """Returns (value, error); value is None for an empty field."""
    text = (text or '').strip().replace(',', '.')
    if not text:
        return None, None
    match = VALUE_PATTERN.match(text)
    if not match:
        return None, _('Enter a number of 0 or more with at most one decimal place.')
    return Decimal(f'{match.group(1)}.{match.group(2) or 0}'), None


def parse_note(text):
    """Returns (note, error); the note is an empty string when nothing was typed."""
    note = ' '.join((text or '').split())
    max_length = Measurement._meta.get_field('note').max_length
    if len(note) > max_length:
        return note, _('The note can have at most %(max)d characters.') % {'max': max_length}
    return note, None


def tolerances_for(article, elements):
    """Tolerance by element id for the article's elements that have a nominal value."""
    records = ArticleElement.objects.filter(article=article, element__in=elements)
    return {
        record.element_id: Tolerance(record.nominal_value, record.tolerance_minus, record.tolerance_plus)
        for record in records
    }


@dataclass
class EntryForm:
    """Values entered for the elements of one article, keyed by element id."""

    elements: list
    raw: dict = field(default_factory=dict)
    values: dict = field(default_factory=dict)
    errors: dict = field(default_factory=dict)
    error: str = ''
    # Tolerance by element id, only for elements with a nominal value (see tolerances_for)
    tolerances: dict = field(default_factory=dict)
    # Note of the measurement
    note: str = ''
    note_error: str = ''

    @classmethod
    def from_post(cls, elements, data, tolerances=None):
        form = cls(elements, raw={e.pk: data.get(f'element_{e.pk}', '') for e in elements},
                   tolerances=tolerances or {})
        form.note, form.note_error = parse_note(data.get('note'))
        for element in elements:
            value, error = parse_value(form.raw[element.pk])
            if error:
                form.errors[element.pk] = error
            elif value is not None:
                form.values[element.pk] = value
        if not form.errors and not form.values:
            form.error = _('Enter at least one value.')
        return form

    @property
    def is_valid(self):
        return not self.errors and not self.error and not self.note_error

    def rows(self):
        """(element, entered text, error, tolerance or None) for the template."""
        return [(e, self.raw.get(e.pk, ''), self.errors.get(e.pk), self.tolerances.get(e.pk)) for e in self.elements]


def save_measurement(article, employee_number, form, user, mes_reference=''):
    """
    Saves the measurement; each value keeps the nominal value and tolerance it was entered against.
    mes_reference is filled only for a measurement opened from the MES (mes/views.py).
    """
    with transaction.atomic():
        measurement = Measurement(
            tenant=article.tenant,
            article=article,
            employee_number=employee_number,
            measured_at=timezone.now(),
            created_by=user,
            note=form.note,
            mes_reference=mes_reference,
        )
        measurement.copy_article_data()
        measurement.save()
        values = []
        for element in form.elements:
            if element.pk in form.values:
                value = MeasurementValue(measurement=measurement, element=element, value=form.values[element.pk])
                value.copy_element_data()
                value.copy_tolerance(form.tolerances.get(element.pk))
                values.append(value)
        MeasurementValue.objects.bulk_create(values)
    return measurement


def todays_measurements(article, elements):
    """
    Today's (local time) measurements of the article, newest first.
    Each gets element_values: its values in the order of elements (None where empty), and
    element_cells: the MeasurementValue records in the same order (for the tolerance colour).
    """
    start = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    measurements = list(
        Measurement.objects.filter(article=article, deleted_at__isnull=True, measured_at__gte=start)
        .prefetch_related('values')
        .order_by('-measured_at')
    )
    for measurement in measurements:
        record_by_element = {record.element_id: record for record in measurement.values.all()}
        measurement.element_cells = [record_by_element.get(element.pk) for element in elements]
        measurement.element_values = [record.value if record else None for record in measurement.element_cells]
    return measurements


def correction_tolerances(measurement, elements):
    """
    Tolerance by element id for correcting a measurement: a saved value keeps the nominal value and
    tolerance it was measured against (none if it had none); an element without a value gets the
    article's current ones, which are saved if a value is added.
    """
    tolerances = tolerances_for(measurement.article, elements)
    for value in measurement.values.all():
        tolerances.pop(value.element_id, None)
        if value.tolerance:
            tolerances[value.element_id] = value.tolerance
    return tolerances


def update_measurement(measurement, employee_number, form, user):
    """
    Saves an admin's correction; returns whether anything changed (then updated_* is set).
    A changed value keeps its nominal value and tolerance; an added value gets form.tolerances.
    """
    existing = {value.element_id: value for value in measurement.values.all()}
    changed = measurement.employee_number != employee_number or measurement.note != form.note
    with transaction.atomic():
        for element in form.elements:
            new_value = form.values.get(element.pk)
            current = existing.get(element.pk)
            if current is not None and new_value is None:
                current.delete()
                changed = True
            elif current is None and new_value is not None:
                value = MeasurementValue(measurement=measurement, element=element, value=new_value)
                value.copy_element_data()
                value.copy_tolerance(form.tolerances.get(element.pk))
                value.save()
                changed = True
            elif current is not None and current.value != new_value:
                current.value = new_value
                current.save(update_fields=['value'])
                changed = True
        if changed:
            measurement.employee_number = employee_number
            measurement.note = form.note
            measurement.updated_at = timezone.now()
            measurement.updated_by = user
            measurement.save(update_fields=['employee_number', 'note', 'updated_at', 'updated_by'])
    return changed
