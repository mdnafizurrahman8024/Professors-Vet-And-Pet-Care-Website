from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme

from .templatetags.clinic import t


def page_expired(request, reason=''):
    """
    A form of a page that was open for long, or from before a log-in in another tab. Nothing was done with it.
    A log-in form opens again, or the next page when that other tab is already logged in.
    """
    words = t('This page was open for too long. Please try again.', 'পেজটি অনেকক্ষণ খোলা ছিল। আবার চেষ্টা করুন।')
    if request.content_type == 'application/json' or request.path.startswith('/api/'):
        return JsonResponse({'message': words}, status=403)
    wanted = request.GET.get('next', '')
    if not (wanted.startswith('/') and url_has_allowed_host_and_scheme(wanted, {request.get_host()}, request.is_secure())):
        wanted = ''
    for_admin = request.path.startswith('/admin/login/') or wanted.startswith('/admin/')
    if request.path.startswith(('/accounts/login/', '/accounts/register/', '/accounts/google/', '/admin/login/')):
        if request.user.is_authenticated and (request.user.is_staff or not for_admin):
            return redirect(wanted or ('manage_home' if for_admin else 'user_dashboard'))
        messages.info(request, words)
        return redirect('manage_login' if for_admin else 'login')
    back = request.headers.get('Referer', '')
    if not url_has_allowed_host_and_scheme(back, {request.get_host()}, request.is_secure()):
        back = '/'
    return render(request, 'core/expired.html', {'back': back}, status=403)
