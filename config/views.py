from django.shortcuts import render
from django.utils.translation import get_language
from django.views.generic import TemplateView

from accounts.mixins import TenantRequiredMixin


def csrf_failure(request, reason=''):
    """
    Refused form (settings.CSRF_FAILURE_VIEW), instead of Django's technical page. Almost always a page
    loaded before a login in another tab of the same browser; static/js/csrf.js prevents most of these.
    """
    return render(request, '403_csrf.html', status=403)


class HomeView(TenantRequiredMixin, TemplateView):
    template_name = 'home.html'


class HelpView(TenantRequiredMixin, TemplateView):
    """
    User guide in the UI language. Each language has its own text (templates/help/content_<language>.html),
    long texts are easier to write and correct there than in the translation files.
    """

    template_name = 'help/help.html'
    LANGUAGES = ('en', 'hr', 'it', 'fr', 'ar')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        language = get_language()
        context['content_template'] = f"help/content_{language if language in self.LANGUAGES else 'en'}.html"
        return context
