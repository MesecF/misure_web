from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class MesConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'mes'
    verbose_name = _('MES launch')
