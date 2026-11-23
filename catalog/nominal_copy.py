"""
Copying nominal values from one article-colour (the source) to other article-colours (the targets).

Every saved nominal value of the source (ArticleElement: nominal value and both tolerances, exactly as
saved for that size) of the chosen elements goes to the target's size with the same name (compared as
text, case-insensitively) and the same element. Sizes the target does not have, and elements that are
not in the target's category, are skipped and reported. Values of the target that the source does not
have stay as they are (nothing is deleted).

A target value that already exists with a different value or tolerance is a conflict: it is overwritten
only in the "overwrite" mode, after the admin confirmed it on the preview; in the "fill" mode it is
kept. An existing equal value is not a conflict. The preview and the copy compute the same plan; its
fingerprint tells whether the data changed between them.
"""

import hashlib
from dataclasses import dataclass, field

from django.db import transaction
from django.utils import timezone

from .models import Article, ArticleElement, CategoryElement
from .nominal import size_sort_key

OVERWRITE = 'overwrite'
FILL = 'fill'
MODES = (OVERWRITE, FILL)


def size_key(size):
    return size.strip().upper()


@dataclass
class Conflict:
    """A target value that exists and differs from the source; values are (nominal, minus, plus)."""

    element: object
    size: str
    old: tuple
    new: tuple
    record: ArticleElement


@dataclass
class TargetPlan:
    """What the copy does to one target article-colour."""

    key: int
    category: object
    code: str
    color: str
    new: list = field(default_factory=list)
    conflicts: list = field(default_factory=list)
    unchanged: int = 0
    # Sizes of the source (with values) the target does not have, and sizes of the target that get nothing
    missing_sizes: list = field(default_factory=list)
    sizes_without_source: list = field(default_factory=list)
    # Chosen elements that are not in the target's category (codes, in the source's order)
    skipped_elements: list = field(default_factory=list)
    # Filled in by apply()
    created: int = 0
    updated: int = 0
    kept: int = 0


@dataclass
class CopyPlan:
    source_articles: list
    elements: list
    targets: list
    fingerprint: str = ''

    @property
    def new_count(self):
        return sum(len(target.new) for target in self.targets)

    @property
    def conflict_count(self):
        return sum(len(target.conflicts) for target in self.targets)

    @property
    def unchanged_count(self):
        return sum(target.unchanged for target in self.targets)


def source_elements(tenant, category, code, color):
    """
    Elements of the source's category that have at least one nominal value on the source, in the
    category's order (the elements the admin can choose to copy).
    """
    articles = Article.objects.filter(tenant=tenant, category=category, code=code, color=color)
    with_values = set(ArticleElement.objects.filter(article__in=articles).values_list('element_id', flat=True))
    return [link.element for link in
            CategoryElement.objects.filter(category=category).select_related('element').order_by('sort_order')
            if link.element_id in with_values]


def plan_copy(tenant, source, targets, elements):
    """
    The copy of the source (category, code, color) to the targets ({key: (category, code, color)})
    for the given elements, without saving anything. The source itself is never a target.
    """
    category, code, color = source
    source_articles = list(Article.objects.filter(tenant=tenant, category=category, code=code, color=color))
    values = {}  # size -> {element_id: (nominal, minus, plus)}
    for record in ArticleElement.objects.filter(article__in=source_articles, element__in=elements).select_related('article'):
        values.setdefault(size_key(record.article.size), {})[record.element_id] = (
            record.nominal_value, record.tolerance_minus, record.tolerance_plus)
    source_sizes = sorted(values, key=size_sort_key)

    plan = CopyPlan(source_articles, list(elements), [])
    category_elements = {}
    lines = []
    ordered = sorted(targets.items(), key=lambda item: (item[1][1], item[1][2], item[1][0].code))
    for key, (target_category, target_code, target_color) in ordered:
        if (target_category.pk, target_code, target_color) == (category.pk, code, color):
            continue
        target = TargetPlan(key, target_category, target_code, target_color)
        plan.targets.append(target)
        if target_category.pk not in category_elements:
            category_elements[target_category.pk] = set(
                CategoryElement.objects.filter(category=target_category).values_list('element_id', flat=True))
        allowed = category_elements[target_category.pk]
        target.skipped_elements = [element.code for element in elements if element.pk not in allowed]
        articles = {size_key(article.size): article for article in Article.objects.filter(
            tenant=tenant, category=target_category, code=target_code, color=target_color)}
        target.missing_sizes = [size for size in source_sizes if size not in articles]
        target.sizes_without_source = sorted((size for size in articles if size not in values), key=size_sort_key)
        existing = {
            (record.article_id, record.element_id): record
            for record in ArticleElement.objects.filter(article__in=articles.values(), element__in=elements)
        }
        for size in source_sizes:
            article = articles.get(size)
            if article is None:
                continue
            for element in elements:
                new = values[size].get(element.pk)
                if new is None or element.pk not in allowed:
                    continue
                record = existing.get((article.pk, element.pk))
                old = None if record is None else (record.nominal_value, record.tolerance_minus, record.tolerance_plus)
                lines.append((article.pk, element.pk, old, new))
                if record is None:
                    target.new.append((article, element, new))
                elif old != new:
                    target.conflicts.append(Conflict(element, article.size, old, new, record))
                else:
                    target.unchanged += 1
    plan.fingerprint = hashlib.sha256(repr(sorted(lines, key=lambda line: line[:2])).encode()).hexdigest()
    return plan


def apply_copy(plan, tenant, user, mode):
    """Saves the plan: new values always, conflicts only in the OVERWRITE mode. Fills the counts of the targets."""
    now = timezone.now()
    to_create, to_update = [], []
    for target in plan.targets:
        for article, element, (nominal, minus, plus) in target.new:
            to_create.append(ArticleElement(
                tenant=tenant, article=article, element=element, created_by=user,
                nominal_value=nominal, tolerance_minus=minus, tolerance_plus=plus,
            ))
        target.created = len(target.new)
        if mode == OVERWRITE:
            for conflict in target.conflicts:
                record = conflict.record
                record.nominal_value, record.tolerance_minus, record.tolerance_plus = conflict.new
                record.updated_at = now
                record.updated_by = user
                to_update.append(record)
            target.updated = len(target.conflicts)
        else:
            target.kept = len(target.conflicts)
    with transaction.atomic():
        ArticleElement.objects.bulk_create(to_create, batch_size=500)
        ArticleElement.objects.bulk_update(
            to_update, ['nominal_value', 'tolerance_minus', 'tolerance_plus', 'updated_at', 'updated_by'],
            batch_size=500)
    return len(to_create), len(to_update)
