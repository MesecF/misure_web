from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _


def ean13_check_digit(first12):
    """Check digit for the first 12 digits of an EAN-13: weights 1,3,1,3,..."""
    total = sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(first12))
    return (10 - total % 10) % 10


def ean13_is_valid(value):
    if len(value) != 13 or not (value.isascii() and value.isdigit()):
        return False
    return ean13_check_digit(value[:12]) == int(value[12])


def validate_ean13(value):
    if not ean13_is_valid(value):
        raise ValidationError(_('"%(value)s" is not a valid EAN-13 barcode.'), params={'value': value})
