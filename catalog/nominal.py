"""
Nominal values of article-colours.

An article-colour is all articles (sizes) with the same code and colour in one category. Nominal
values are kept per article and element (ArticleElement); the admin maintains them for a whole
article-colour at once: one row per element of the category, one column per size. The tolerance is
entered once per element and saved to every size that has a nominal value.
"""

import re
from dataclasses import dataclass, field
from decimal import Decimal

from django.contrib.postgres.aggregates import ArrayAgg
from django.db import transaction
from django.db.models import Count, Exists, Min, OuterRef, Q
from django.utils import timezone

from measurements.entry import parse_value

from .models import Article, ArticleElement, Category, CategoryElement

NUMERIC_SIZE = re.compile(r'^\d+(?:[.,]\d+)?$')
# S, L, XS, XXL, 2XL, 3XL ...
LETTER_SIZE = re.compile(r'^(?:(\d+)X|(X*))([SL])$')


def size_sort_key(size):
    """
    Order of sizes, which have no order in the database: numbers by value (46, 48, 50), then
    letter sizes in the usual order (XS, S, M, L, XL, XXL = 2XL), then everything else alphabetically.
    """
    text = size.strip().upper()
    if NUMERIC_SIZE.match(text):
        return 0, Decimal(text.replace(',', '.')), text
    if text == 'M':
        return 1, 0, text
    match = LETTER_SIZE.match(text)
    if match:
        steps = (int(match.group(1)) if match.group(1) else len(match.group(2))) + 1
        return 1, steps if match.group(3) == 'L' else -steps, text
    return 2, 0, text


def article_colours(tenant, search='', category_filter='', active_only=False):
    """
    The tenant's article-colours as dicts: code, color, category_id, category__code, size_count,
    sizes (unordered, see size_sort_key), nominal_count (sizes that have at least one nominal value)
    and key (id of one of its articles, which identifies the article-colour in forms). The search
    looks in the article code only. active_only: inactive articles (sizes) are left out, and so is an
    article-colour whose sizes are all inactive.
    """
    articles = Article.objects.filter(tenant=tenant)
    if active_only:
        articles = articles.filter(is_active=True)
    if search:
        articles = articles.filter(code__icontains=search)
    if category_filter.isascii() and category_filter.isdigit():
        articles = articles.filter(category_id=category_filter)
    has_nominal = Exists(ArticleElement.objects.filter(article=OuterRef('pk')))
    return (
        articles.annotate(has_nominal=has_nominal)
        .values('code', 'color', 'category_id', 'category__code')
        .annotate(size_count=Count('pk'), nominal_count=Count('pk', filter=Q(has_nominal=True)), key=Min('pk'),
                  sizes=ArrayAgg('size'))
        .order_by('code', 'color', 'category__code')
    )


def colours_of(tenant, article_ids):
    """The article-colours of the given articles as (category, code, color), each once, ordered."""
    articles = Article.objects.filter(tenant=tenant, pk__in=article_ids).select_related('category')
    colours = {(article.category, article.code, article.color) for article in articles}
    return sorted(colours, key=lambda colour: (colour[1], colour[2], colour[0].code))


def colour_keys(tenant, article_ids):
    """
    The article-colours of the given articles as {key: (category, code, color)}, ordered like the list;
    the key is the smallest id of its articles, as in article_colours().
    """
    articles = Article.objects.filter(tenant=tenant, pk__in=article_ids)
    wanted = set(articles.values_list('category_id', 'code', 'color'))
    if not wanted:
        return {}
    categories = {category.pk: category for category in
                  Category.objects.filter(pk__in={category_id for category_id, _code, _color in wanted})}
    rows = (
        Article.objects.filter(tenant=tenant, code__in={code for _category, code, _color in wanted})
        .values('category_id', 'code', 'color').annotate(key=Min('pk'))
        .order_by('code', 'color', 'category__code')
    )
    return {row['key']: (categories[row['category_id']], row['code'], row['color'])
            for row in rows if (row['category_id'], row['code'], row['color']) in wanted}


def as_text(value):
    return '' if value is None else str(value)


@dataclass
class Cell:
    """Nominal value of one element for one size."""

    article: Article
    name: str
    text: str = ''
    error: str = ''
    value: Decimal | None = None


@dataclass
class Row:
    """One element: its tolerance and the nominal value of every size."""

    element: object
    minus_name: str
    plus_name: str
    minus_text: str = ''
    plus_text: str = ''
    minus_error: str = ''
    plus_error: str = ''
    minus: Decimal = Decimal(0)
    plus: Decimal = Decimal(0)
    # The sizes have different tolerances saved (possible after imports of different files)
    mixed: bool = False
    cells: list = field(default_factory=list)


class NominalGrid:
    """Nominal values of an article-colour as shown and saved on its page."""

    def __init__(self, tenant, category, code, color):
        self.tenant = tenant
        self.category = category
        self.code = code
        self.color = color
        self.articles = sorted(
            Article.objects.filter(tenant=tenant, category=category, code=code, color=color),
            key=lambda article: size_sort_key(article.size),
        )
        # Also inactive elements: they keep their values and may be activated again
        elements = [link.element for link in
                    CategoryElement.objects.filter(category=category).select_related('element').order_by('sort_order')]
        self.existing = {
            (record.article_id, record.element_id): record
            for record in ArticleElement.objects.filter(article__in=self.articles, element__in=elements)
        }
        self.rows = [self.row_from_database(element) for element in elements]
        self.has_errors = False

    def row_from_database(self, element):
        row = Row(element, f'tolerance_minus_{element.pk}', f'tolerance_plus_{element.pk}')
        tolerances = []
        for article in self.articles:
            record = self.existing.get((article.pk, element.pk))
            row.cells.append(Cell(article, f'nominal_{element.pk}_{article.pk}',
                                  as_text(record.nominal_value if record else None)))
            if record:
                tolerances.append((record.tolerance_minus, record.tolerance_plus))
        if tolerances:
            row.minus_text, row.plus_text = (as_text(value) for value in tolerances[0])
            row.mixed = len(set(tolerances)) > 1
        return row

    def read(self, data):
        """Takes the entered texts from the posted form and checks them; returns whether all are valid."""
        self.has_errors = False
        for row in self.rows:
            row.minus_text = data.get(row.minus_name, '').strip()
            row.plus_text = data.get(row.plus_name, '').strip()
            # An empty tolerance is 0
            minus, row.minus_error = parse_value(row.minus_text)
            plus, row.plus_error = parse_value(row.plus_text)
            row.minus = minus or Decimal(0)
            row.plus = plus or Decimal(0)
            for cell in row.cells:
                cell.text = data.get(cell.name, '').strip()
                cell.value, cell.error = parse_value(cell.text)
            if row.minus_error or row.plus_error or any(cell.error for cell in row.cells):
                self.has_errors = True
        return not self.has_errors

    def save(self, user):
        """
        Saves the values read with read(). An emptied nominal value deletes the record of that size.
        Returns (created, changed, deleted).
        """
        now = timezone.now()
        to_create, to_update, to_delete = [], [], []
        for row in self.rows:
            for cell in row.cells:
                record = self.existing.get((cell.article.pk, row.element.pk))
                new = (cell.value, row.minus, row.plus)
                if cell.value is None:
                    if record:
                        to_delete.append(record.pk)
                elif record is None:
                    to_create.append(ArticleElement(
                        tenant=self.tenant, article=cell.article, element=row.element, created_by=user,
                        nominal_value=cell.value, tolerance_minus=row.minus, tolerance_plus=row.plus,
                    ))
                elif (record.nominal_value, record.tolerance_minus, record.tolerance_plus) != new:
                    record.nominal_value, record.tolerance_minus, record.tolerance_plus = new
                    record.updated_at = now
                    record.updated_by = user
                    to_update.append(record)
        with transaction.atomic():
            ArticleElement.objects.filter(pk__in=to_delete).delete()
            ArticleElement.objects.bulk_create(to_create)
            ArticleElement.objects.bulk_update(
                to_update, ['nominal_value', 'tolerance_minus', 'tolerance_plus', 'updated_at', 'updated_by'])
        return len(to_create), len(to_update), len(to_delete)
