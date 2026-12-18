"""Opening measurement entry from a MES (docs/TODO-mes-launch.md)."""

import hashlib
import secrets
from datetime import timedelta

from django.db import models
from django.utils.translation import gettext_lazy as _

from accounts.models import Tenant


def hash_secret(raw):
    """Keys and tokens are stored only as a SHA-256 hash; the raw value is shown or sent once."""
    return hashlib.sha256(raw.encode()).hexdigest()


class ApiKey(models.Model):
    """
    Key with which a company's MES asks for a launch link. Created, replaced and revoked by the
    superadmin in Django admin; the key itself is shown only once, when it is created.
    """

    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, related_name='api_keys', verbose_name=_('tenant'))
    name = models.CharField(_('name'), max_length=100, help_text=_('Who uses the key, e.g. the MES application.'))
    prefix = models.CharField(_('prefix'), max_length=8, editable=False,
                              help_text=_('Start of the key, to recognise it.'))
    key_hash = models.CharField(max_length=64, unique=True, editable=False)
    is_active = models.BooleanField(_('active'), default=True)
    created_at = models.DateTimeField(_('created at'), auto_now_add=True)
    last_used_at = models.DateTimeField(_('last used at'), null=True, blank=True, editable=False)

    class Meta:
        db_table = 'api_key'
        ordering = ['tenant__name', 'name']
        verbose_name = _('API key')
        verbose_name_plural = _('API keys')

    def __str__(self):
        return f'{self.tenant} · {self.name} ({self.prefix}…)'

    def set_new_key(self):
        """Gives the record a new random key and returns it (it cannot be read back later)."""
        raw = secrets.token_urlsafe(32)
        self.prefix = raw[:8]
        self.key_hash = hash_secret(raw)
        return raw

    @classmethod
    def find(cls, raw):
        """The active key of an active tenant, or None."""
        if not raw:
            return None
        return (cls.objects.select_related('tenant')
                .filter(key_hash=hash_secret(raw), is_active=True, tenant__is_active=True).first())


class LaunchToken(models.Model):
    """One-time link that opens measurement entry logged in, with employee and article filled in."""

    VALID_FOR = timedelta(minutes=2)

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name='+', verbose_name=_('tenant'))
    api_key = models.ForeignKey(ApiKey, on_delete=models.CASCADE, related_name='launch_tokens',
                                verbose_name=_('API key'))
    token_hash = models.CharField(max_length=64, unique=True)
    employee_number = models.PositiveIntegerField(_('employee number'))
    barcode = models.CharField(_('barcode'), max_length=13)
    mes_reference = models.CharField(_('MES reference'), max_length=100, blank=True, default='')
    created_at = models.DateTimeField(_('created at'), auto_now_add=True)
    expires_at = models.DateTimeField(_('expires at'))
    used_at = models.DateTimeField(_('used at'), null=True, blank=True)

    class Meta:
        db_table = 'launch_token'
        ordering = ['-created_at']
        verbose_name = _('launch link')
        verbose_name_plural = _('launch links')

    def __str__(self):
        return f'{self.tenant} · {self.employee_number} · {self.barcode} @ {self.created_at:%Y-%m-%d %H:%M}'
