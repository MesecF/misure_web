from django.contrib import admin, messages
from django.utils.translation import gettext as _

from catalog.admin import ReadOnlyAdmin

from .models import ApiKey, LaunchToken


@admin.register(ApiKey)
class ApiKeyAdmin(admin.ModelAdmin):
    """
    A new key is generated when the record is added and shown once in a message. To replace a key,
    add a new one and deactivate the old one; to revoke it, deactivate it.
    """

    list_display = ('tenant', 'name', 'prefix', 'is_active', 'created_at', 'last_used_at')
    list_filter = ('tenant', 'is_active')
    fields = ('tenant', 'name', 'is_active', 'prefix', 'created_at', 'last_used_at')
    readonly_fields = ('prefix', 'created_at', 'last_used_at')

    def get_readonly_fields(self, request, obj=None):
        # The tenant of an existing key cannot change: a new key is made for another tenant
        return self.readonly_fields + (('tenant',) if obj else ())

    def save_model(self, request, obj, form, change):
        raw = None if change else obj.set_new_key()
        super().save_model(request, obj, form, change)
        if raw:
            messages.warning(request, _('New API key: %(key)s. Copy it now: it is not shown again.') % {'key': raw})


@admin.register(LaunchToken)
class LaunchTokenAdmin(ReadOnlyAdmin):
    list_display = ('created_at', 'tenant', 'employee_number', 'barcode', 'mes_reference', 'expires_at', 'used_at')
    list_filter = ('tenant',)
    search_fields = ('barcode', 'mes_reference', 'employee_number')
    exclude = ('token_hash',)
