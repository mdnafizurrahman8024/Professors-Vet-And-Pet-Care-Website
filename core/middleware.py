from django.utils.cache import patch_cache_control


class PrivatePages:
    """Pages of someone who is logged in are never stored by the browser, the offline copy or a proxy."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        private = request.path.startswith(('/accounts/', '/manage/', '/admin/', '/messages/')) or (
            request.path.startswith('/api/') and request.headers.get('Authorization'))
        if not private and not request.path.startswith(('/static/', '/media/')):
            private = getattr(request, 'user', None) is not None and request.user.is_authenticated
        if private:
            patch_cache_control(response, private=True, no_store=True)
        return response
