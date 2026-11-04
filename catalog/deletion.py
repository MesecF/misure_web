"""
Deleting categories, elements and articles for good. Only records that are not used in any
measurement can be deleted; deleted measurements do not count as use and are removed with them.
Used records are deactivated instead.

The checks run again inside the deletion: a measurement saved in the meantime on another device
makes the database refuse the deletion (PROTECT / foreign key), and the caller reports it.
"""

from django.db import transaction
from django.db.models import Exists, OuterRef
from django.utils.translation import gettext as _

from measurements.models import Measurement, MeasurementValue

from .models import Article, CategoryElement


class CannotDelete(Exception):
    """The record is used; the message says why."""


# Annotations for the lists: is the "Delete" button shown

def article_used():
    return Exists(Measurement.objects.filter(article=OuterRef('pk'), deleted_at__isnull=True))


def element_used():
    return Exists(MeasurementValue.objects.filter(element=OuterRef('pk'), measurement__deleted_at__isnull=True))


def category_used():
    # Measurements are linked to the category only by the code they were taken with (it cannot be
    # changed once the category has measurements, see CategoryForm)
    return Exists(Measurement.objects.filter(tenant=OuterRef('tenant'), category_code=OuterRef('code'),
                                             deleted_at__isnull=True))


def category_has_articles():
    return Exists(Article.objects.filter(category=OuterRef('pk')))


# Deleting

def delete_article(article):
    if Measurement.objects.filter(article=article, deleted_at__isnull=True).exists():
        raise CannotDelete(_('"%(record)s" cannot be deleted because it has measurements. You can deactivate it.')
                           % {'record': article})
    with transaction.atomic():
        # Its deleted measurements go with it (their values are deleted by CASCADE)
        Measurement.objects.filter(article=article, deleted_at__isnull=False).delete()
        article.delete()


def delete_element(element):
    if MeasurementValue.objects.filter(element=element, measurement__deleted_at__isnull=True).exists():
        raise CannotDelete(_('"%(record)s" cannot be deleted because it has measured values. '
                             'You can deactivate it.') % {'record': element})
    with transaction.atomic():
        # Values in deleted measurements; a deleted measurement left without any value goes too
        values = MeasurementValue.objects.filter(element=element, measurement__deleted_at__isnull=False)
        measurement_ids = list(values.values_list('measurement_id', flat=True))
        values.delete()
        Measurement.objects.filter(pk__in=measurement_ids, deleted_at__isnull=False, values__isnull=True).delete()
        CategoryElement.objects.filter(element=element).delete()
        element.delete()


def delete_category(category):
    if Measurement.objects.filter(tenant=category.tenant, category_code=category.code,
                                  deleted_at__isnull=True).exists():
        raise CannotDelete(_('"%(record)s" cannot be deleted because it has measurements. You can deactivate it.')
                           % {'record': category})
    if category.articles.exists():
        raise CannotDelete(_('"%(record)s" cannot be deleted because it has articles. '
                             'Delete the articles first.') % {'record': category})
    with transaction.atomic():
        CategoryElement.objects.filter(category=category).delete()
        category.delete()
