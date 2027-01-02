import json

from django.utils import translation
from django.utils.cache import patch_cache_control

from .bangla import is_bangla, say, translate_page
from .models import clinic_of_page


class OurPage:
    """Marks every answer of the clinic, so static/sw.js can tell it from the page the host shows while the site wakes up."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response['X-Clinic'] = '1'
        return response


class Language:
    """
    Finishes a Bangla page: fixed words that are not in the template twice, digits and times.
    ?lang=bn opens one page in that language, for links from the app and from emails.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        asked = request.GET.get('lang')
        if asked in ('en', 'bn'):
            translation.activate(asked)
            request.LANGUAGE_CODE = asked
        response = self.get_response(request)
        if response.streaming or not is_bangla():
            return response
        kind = response.get('Content-Type', '')
        if kind.startswith('text/html'):
            response.content = translate_page(response.content.decode(response.charset))
        elif kind.startswith('application/json') and len(response.content) < 4000:
            data = json.loads(response.content)
            if isinstance(data, dict):
                texts = {key: say(data[key]) for key in ('message', 'warning', 'coupon_error') if isinstance(data.get(key), str) and data[key]}
                if texts:
                    response.content = json.dumps({**data, **texts}, ensure_ascii=False).encode()
        return response


class OneClinicPerPage:
    """Every question to the database is a trip to Supabase and back, so reading a page asks for the clinic once."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method != 'GET':
            return self.get_response(request)
        token = clinic_of_page.set([])
        try:
            return self.get_response(request)
        finally:
            clinic_of_page.reset(token)


class DailyReminders:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if not request.path.startswith(('/static/', '/media/')):
            from appointments.reminders import run_once_a_day
            run_once_a_day()
        return response


class PrivatePages:
    """Pages of someone who is logged in are never stored by the browser, the offline copy or a proxy."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        private = request.path.startswith(('/accounts/', '/admin/', '/messages/')) or (
            request.path.startswith('/api/') and request.headers.get('Authorization'))
        if not private and not request.path.startswith(('/static/', '/media/')):
            private = getattr(request, 'user', None) is not None and request.user.is_authenticated
        if private:
            patch_cache_control(response, private=True, no_store=True)
        return response
