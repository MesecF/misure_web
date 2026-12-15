"""Export of the filtered articles and elements to Excel (.xlsx) and CSV, and of the nominal values list."""

from django.utils.translation import gettext as _

from config.exports import csv_response, local, xlsx_response

from .nominal import size_sort_key


def audit(record):
    """Active flag and who created and last changed the record."""
    return [_('Yes') if record.is_active else _('No'),
            record.created_by.username, local(record.created_at),
            record.updated_by.username if record.updated_by else None, local(record.updated_at)]


def audit_header():
    return [_('Active'), _('Created by'), _('Created at'), _('Changed by'), _('Changed at')]


def article_header():
    return [_('Code'), _('Color'), _('Size'), _('Category'), _('Category name'), _('Barcode'), *audit_header()]


def article_rows(articles):
    """Barcodes stay text, so Excel does not turn them into numbers."""
    for a in articles:
        yield [a.code, a.color, a.size, a.category.code, a.category.name, a.barcode, *audit(a)]


def element_header():
    return [_('Code'), _('Name'), _('Unit'), _('Categories'), *audit_header()]


def element_rows(elements):
    """Categories: codes of the categories the element is measured in."""
    for e in elements:
        categories = ', '.join(sorted(link.category.code for link in e.category_elements.all()))
        yield [e.code, e.name, e.unit, categories, *audit(e)]


def nominal_header():
    return [_('Code'), _('Color'), _('Category'), _('Sizes'), _('Nominal values')]


def nominal_status(row):
    """The nominal values column of the list as text."""
    if row['nominal_count'] == 0:
        return _('None')
    if row['nominal_count'] == row['size_count']:
        return _('All sizes')
    return _('%(count)s of %(total)s sizes') % {'count': row['nominal_count'], 'total': row['size_count']}


def nominal_rows(colours):
    """colours: catalog.nominal.article_colours(); the sizes in their usual order, in one cell."""
    for row in colours:
        sizes = ', '.join(sorted(row['sizes'], key=size_sort_key))
        yield [row['code'], row['color'], row['category__code'], sizes, nominal_status(row)]


def export(file_format, title, header, rows, filename):
    if file_format == 'xlsx':
        return xlsx_response(title, header, rows, filename)
    return csv_response(header, rows, filename)
