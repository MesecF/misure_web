// Security token (CSRF) taken from the cookie at the moment a form or HTMX request is sent, not the
// one written into the page when it was loaded. Logging in (e.g. in another tab of the same browser)
// replaces the token; a page loaded before that would otherwise send an outdated one and be refused (403).
(function () {
  function currentToken() {
    const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : null;
  }

  // Ordinary forms: capture phase, so the field is updated before the form is sent
  document.addEventListener('submit', (event) => {
    const token = currentToken();
    if (token && event.target instanceof HTMLFormElement) {
      event.target.querySelectorAll('input[name="csrfmiddlewaretoken"]').forEach((input) => {
        input.value = token;
      });
    }
  }, true);

  // HTMX requests: the header and, for forms, the posted field (Django checks the field first)
  document.body.addEventListener('htmx:configRequest', (event) => {
    const token = currentToken();
    if (!token || event.detail.verb === 'get') {
      return;
    }
    event.detail.headers['X-CSRFToken'] = token;
    if (event.detail.parameters.csrfmiddlewaretoken !== undefined) {
      event.detail.parameters.csrfmiddlewaretoken = token;
    }
  });
})();
