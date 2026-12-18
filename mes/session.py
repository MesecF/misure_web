"""
The launch of the current browser session: which employee, article and MES reference the entry
page was opened for. Only one launch at a time; it ends when its measurement is saved.
"""

SESSION_LAUNCH = 'mes_launch'

# The entry page in launch mode is opened in a window of the MES page (window.open). Django's
# default Cross-Origin-Opener-Policy "same-origin" would cut the link to that page, and then the
# window could not tell the MES that the measurement was saved (window.opener.postMessage).
OPENER_POLICY = 'unsafe-none'


def start_launch(request, token):
    request.session[SESSION_LAUNCH] = {
        'id': token.pk,
        'employee_number': token.employee_number,
        'barcode': token.barcode,
        'mes_reference': token.mes_reference,
    }


def current_launch(request, launch_id):
    """The session's launch if launch_id (from the page) is that launch, otherwise None."""
    launch = request.session.get(SESSION_LAUNCH)
    if launch and launch_id and str(launch['id']) == str(launch_id):
        return launch
    return None


def end_launch(request):
    request.session.pop(SESSION_LAUNCH, None)


def allow_opener(response):
    response['Cross-Origin-Opener-Policy'] = OPENER_POLICY
    return response
