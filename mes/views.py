"""
Opening measurement entry from a MES (docs/TODO-mes-launch.md):
1. The MES asks for a launch link: POST /api/launch with the company's API key.
2. The MES page opens the link in a window (window.open); the link logs in the company's "user"
   account and opens "New measurement" with the employee and article filled in and locked.
3. After the measurement is saved, the window tells the MES page (postMessage) and closes.
"""

import json
import secrets

from django.contrib.auth import login
from django.contrib.auth.decorators import login_not_required
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from accounts.models import User
from measurements.entry import find_article, parse_employee_number

from .models import ApiKey, LaunchToken, hash_secret
from .session import allow_opener, start_launch

API_KEY_HEADER = 'X-API-Key'
LOGIN_BACKEND = 'accounts.backends.TenantModelBackend'


def launch_user(tenant):
    """The account a launch logs in: the company's "user" account."""
    return User.objects.filter(tenant=tenant, role=User.Role.USER, is_active=True).first()


def api_error(message, status):
    return JsonResponse({'error': message}, status=status)


@login_not_required
@csrf_exempt
@require_POST
def launch_api(request):
    """
    Request (JSON): employee_number, barcode (EAN-13 or EPC), mes_reference (optional).
    Answer: {"url": one-time launch link} or {"error": message}.
    """
    api_key = ApiKey.find(request.headers.get(API_KEY_HEADER))
    if api_key is None:
        return api_error(_('Invalid API key.'), 401)
    try:
        data = json.loads(request.body)
    except (ValueError, UnicodeDecodeError):
        data = None
    if not isinstance(data, dict):
        return api_error(_('The request is not valid JSON.'), 400)

    employee_number, message = parse_employee_number(str(data.get('employee_number') or ''))
    if message:
        return api_error(message, 400)
    mes_reference = str(data.get('mes_reference') or '').strip()
    max_length = LaunchToken._meta.get_field('mes_reference').max_length
    if len(mes_reference) > max_length:
        return api_error(_('The MES reference can have at most %(max)d characters.') % {'max': max_length}, 400)
    # The article must exist (and be active) before a window is opened for it
    article, message = find_article(api_key.tenant, str(data.get('barcode') or ''))
    if message:
        return api_error(message, 404)
    if launch_user(api_key.tenant) is None:
        return api_error(_('The company has no active "user" account.'), 409)

    raw = secrets.token_urlsafe(32)
    now = timezone.now()
    LaunchToken.objects.create(
        tenant=api_key.tenant,
        api_key=api_key,
        token_hash=hash_secret(raw),
        employee_number=employee_number,
        barcode=article.barcode,
        mes_reference=mes_reference,
        expires_at=now + LaunchToken.VALID_FOR,
    )
    ApiKey.objects.filter(pk=api_key.pk).update(last_used_at=now)
    return JsonResponse({'url': request.build_absolute_uri(reverse('mes:launch', args=[raw]))})


@login_not_required
@require_GET
def launch(request, token):
    """Opens the one-time link: logs in and goes to the entry page in launch mode."""
    now = timezone.now()
    with transaction.atomic():
        record = (LaunchToken.objects.select_for_update(of=('self',)).select_related('tenant')
                  .filter(token_hash=hash_secret(token), used_at__isnull=True, expires_at__gt=now,
                          tenant__is_active=True)
                  .first())
        if record is not None:
            record.used_at = now
            record.save(update_fields=['used_at'])
    user = launch_user(record.tenant) if record else None
    if user is None:
        return allow_opener(render(request, 'mes/launch_invalid.html', status=410))
    # Measurements from the MES are always entered by the "user" account: anyone else on this browser
    # (the company's admin, another company) is switched. If the "user" account is already logged in,
    # there is no new login: it would change the CSRF token and outdate the other open tabs.
    if request.user.pk != user.pk:
        login(request, user, backend=LOGIN_BACKEND)
    start_launch(request, record)
    return allow_opener(redirect(f"{reverse('measurements:entry')}?launch={record.pk}"))
