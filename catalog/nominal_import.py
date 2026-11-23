"""
Import of nominal values from an xlsx or csv file into the selected article-colours.

File layout (xlsx: only the first sheet; csv: ';' delimiter): row 1 is the header, column D is the
element code, G the tolerance minus, H the tolerance plus, and from column K on there is one column
per size, the size being written in the header. The sizes are listed twice: the first set holds the
values measured without tension, the second set the values in tension. An element has values in
one of the two sets only; which one is not saved.

Rules: a row whose element is not in the category of any selected article-colour (also an
unknown or empty element code) is ignored without an error; an element that is in the category of
some selected article-colours only is skipped for the others. An empty tolerance is 0; an empty
nominal value skips that size (a saved value stays); elements not in the file keep their values;
a row with values in both sets, a repeated element code or a wrong number is rejected. Valid rows
are imported, the rest is reported. Elements of the category that get no value from the file are
reported for each article-colour (unless their row was rejected).
"""

import csv
import io
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _
from openpyxl import load_workbook

from measurements.entry import parse_value

from .importers import InvalidFile, RejectedRow, decode
from .models import Article, ArticleElement, CategoryElement, Element
from .nominal import size_sort_key

ELEMENT_COLUMN = 3  # D
MINUS_COLUMN = 6  # G
PLUS_COLUMN = 7  # H
FIRST_SIZE_COLUMN = 10  # K

XLSX_SIGNATURE = b'PK\x03\x04'


class NominalFileError(Exception):
    """The file cannot be used at all; the message says why."""


@dataclass
class FileRow:
    """A valid row of the file: an element, its tolerance and the nominal value per size."""

    element: Element
    minus: Decimal
    plus: Decimal
    values: dict


@dataclass
class ColourReport:
    """What the import did to one article-colour."""

    code: str
    color: str
    category_code: str
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    # Sizes of the article-colour that are not in the file, and sizes of the file it does not have
    sizes_not_in_file: list = field(default_factory=list)
    unknown_sizes: list = field(default_factory=list)
    # Codes of the category's elements that get no value from the file (in the category's order)
    missing_elements: list = field(default_factory=list)


@dataclass
class NominalImportResult:
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    rejected: list = field(default_factory=list)
    colours: list = field(default_factory=list)


def cell_text(value):
    """A cell as text; numbers from Excel without a needless '.0' (size 46, not 46.0)."""
    if value is None:
        return ''
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, (int, float)):
        # Rounded: a calculated cell may hold 12.100000000000001
        return format(Decimal(str(round(value, 6))).normalize(), 'f')
    return str(value).strip()


def read_table(data):
    """Rows of the first sheet of an xlsx file or of a csv file, as lists of cell values."""
    if data.startswith(XLSX_SIGNATURE):
        try:
            workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
            return [list(row) for row in workbook.worksheets[0].iter_rows(values_only=True)]
        except Exception:
            raise NominalFileError(_('The file cannot be read as an Excel (.xlsx) workbook.')) from None
    try:
        return list(csv.reader(io.StringIO(decode(data), newline=''), delimiter=';'))
    except (InvalidFile, csv.Error):
        raise NominalFileError(
            _('The file cannot be read. Use an Excel (.xlsx) file or a CSV file delimited by semicolons.')) from None


def size_sets(header):
    """
    The size columns of the header as one or two sets of (column index, size). The second set
    starts where the first size is written again.
    """
    columns = [(index, cell_text(value).upper()) for index, value in enumerate(header)
               if index >= FIRST_SIZE_COLUMN and cell_text(value)]
    if not columns:
        raise NominalFileError(_('The file has no sizes in the header (from column K on).'))
    first_size = columns[0][1]
    second_start = next((position for position, (_index, size) in enumerate(columns)
                         if position > 0 and size == first_size), None)
    sets = [columns] if second_start is None else [columns[:second_start], columns[second_start:]]
    for size_set in sets:
        repeated = [size for size, count in Counter(size for _index, size in size_set).items() if count > 1]
        if repeated:
            raise NominalFileError(_('Size "%(size)s" is written more than once in a set of sizes in the header.')
                                   % {'size': repeated[0]})
    return sets


def parse_number(raw, column, reasons):
    """The number in the cell or None when it is empty; a wrong number adds a reason."""
    text = cell_text(raw)
    value, error = parse_value(text)
    if error:
        reasons.append(_('%(column)s: "%(value)s" is not a number of 0 or more with at most one decimal place.')
                       % {'column': column, 'value': text})
    return value


def parse_file(data, tenant, relevant_ids):
    """
    Returns (sizes in the file, valid FileRows, RejectedRows, ids of the elements of rejected rows).
    Rows of elements whose id is not in relevant_ids (and of unknown or empty codes) are ignored.
    """
    table = read_table(data)
    if not table:
        raise NominalFileError(_('The file is empty.'))
    sets = size_sets(table[0])
    sizes = list(dict.fromkeys(size for size_set in sets for _index, size in size_set))
    elements = {element.code.upper(): element for element in Element.objects.filter(tenant=tenant)}

    def cell(row, index):
        return row[index] if index < len(row) else None

    def code_of(row):
        return Element.normalize_code(cell_text(cell(row, ELEMENT_COLUMN)))

    data_rows = [
        (line, row) for line, row in enumerate(table[1:], start=2)
        if code_of(row) in elements and elements[code_of(row)].pk in relevant_ids
    ]
    code_counts = Counter(code_of(row) for _line, row in data_rows)

    rows, rejected, rejected_ids = [], [], set()
    for line, row in data_rows:
        reasons = []
        code = code_of(row)
        if code_counts[code] > 1:
            reasons.append(_('Element code appears more than once in the file.'))
        # An empty tolerance is 0
        minus = parse_number(cell(row, MINUS_COLUMN), 'Tol-', reasons) or Decimal(0)
        plus = parse_number(cell(row, PLUS_COLUMN), 'Tol+', reasons) or Decimal(0)
        values_by_set = []
        for size_set in sets:
            values = {}
            for index, size in size_set:
                value = parse_number(cell(row, index), size, reasons)
                if value is not None:
                    values[size] = value
            if values:
                values_by_set.append(values)
        if len(values_by_set) > 1:
            reasons.append(_('The row has nominal values both without tension and in tension.'))
        elif not values_by_set and not reasons:
            reasons.append(_('The row has no nominal values.'))
        if reasons:
            content = ';'.join(cell_text(value) for value in row).rstrip(';')
            rejected.append(RejectedRow(line, content, reasons))
            rejected_ids.add(elements[code].pk)
        else:
            rows.append(FileRow(elements[code], minus, plus, values_by_set[0]))
    return sizes, rows, rejected, rejected_ids


def import_nominal_values(data, tenant, user, colours):
    """
    Imports the file content (bytes) into the article-colours, given as (category, code, color).
    Raises NominalFileError when the file cannot be used.
    """
    colours = list(dict.fromkeys(colours))
    # Elements of each category, in the category's order
    category_elements = {}
    for category, _code, _color in colours:
        if category.pk not in category_elements:
            category_elements[category.pk] = list(
                CategoryElement.objects.filter(category=category).order_by('sort_order')
                .values_list('element_id', 'element__code'))
    relevant_ids = {element_id for elements in category_elements.values() for element_id, _code in elements}

    sizes, rows, rejected, rejected_ids = parse_file(data, tenant, relevant_ids)
    result = NominalImportResult(rejected=rejected)
    now = timezone.now()
    to_create, to_update = [], []

    for category, code, color in colours:
        report = ColourReport(code, color, category.code)
        result.colours.append(report)
        articles = {article.size.strip().upper(): article
                    for article in Article.objects.filter(tenant=tenant, category=category, code=code, color=color)}
        report.sizes_not_in_file = sorted(set(articles) - set(sizes), key=size_sort_key)
        report.unknown_sizes = [size for size in sizes if size not in articles]
        element_ids = {element_id for element_id, _code in category_elements[category.pk]}
        # Elements that get at least one value for this article-colour
        covered = set()
        existing = {
            (record.article_id, record.element_id): record
            for record in ArticleElement.objects.filter(article__in=articles.values(),
                                                        element__in=[row.element for row in rows])
        }
        for row in rows:
            if row.element.pk not in element_ids:
                continue
            for size, value in row.values.items():
                article = articles.get(size)
                if article is None:
                    continue
                covered.add(row.element.pk)
                record = existing.get((article.pk, row.element.pk))
                new = (value, row.minus, row.plus)
                if record is None:
                    to_create.append(ArticleElement(
                        tenant=tenant, article=article, element=row.element, created_by=user,
                        nominal_value=value, tolerance_minus=row.minus, tolerance_plus=row.plus,
                    ))
                    report.created += 1
                elif (record.nominal_value, record.tolerance_minus, record.tolerance_plus) != new:
                    record.nominal_value, record.tolerance_minus, record.tolerance_plus = new
                    record.updated_at = now
                    record.updated_by = user
                    to_update.append(record)
                    report.updated += 1
                else:
                    report.unchanged += 1
        report.missing_elements = [element_code for element_id, element_code in category_elements[category.pk]
                                   if element_id not in covered and element_id not in rejected_ids]
        result.created += report.created
        result.updated += report.updated
        result.unchanged += report.unchanged

    with transaction.atomic():
        ArticleElement.objects.bulk_create(to_create, batch_size=500)
        ArticleElement.objects.bulk_update(
            to_update, ['nominal_value', 'tolerance_minus', 'tolerance_plus', 'updated_at', 'updated_by'],
            batch_size=500)
    return result
