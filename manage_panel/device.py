"""The admin as an app: its log-in, the files a browser needs to install it, and notifications on that device."""
import json

from django.contrib import messages
from django.contrib.auth import login, logout
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.templatetags.static import static
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from accounts.admin_access import is_clinic_admin
from accounts.backends import EmailOrPhoneBackend
from core.bangla import is_bangla
from core.templatetags.clinic import t
from inbox.models import Browser
from inbox.web_push import public_key

from .forms import INPUT

MONTH = 60 * 60 * 24 * 30


def log_in_page(request, refused=False, email=''):
    back = request.GET.get('next') or request.get_full_path()
    if not back.startswith('/admin/') or back.startswith('/admin/login') or not url_has_allowed_host_and_scheme(back, None):
        back = '/admin/'
    return render(request, 'manage/login.html', {'next': back, 'refused': refused, 'email': email, 'INPUT': INPUT},
                  status=403 if refused else 200)


def log_in(request):
    if request.method != 'POST':
        return redirect('manage_home') if is_clinic_admin(request.user) else log_in_page(request)
    email = request.POST.get('email', '').strip()
    user = EmailOrPhoneBackend().authenticate(request, username=email, password=request.POST.get('password', ''))
    # The same answer for a wrong password and for a customer, so this page tells nothing about accounts.
    if not is_clinic_admin(user):
        messages.error(request, t('Wrong email or password. After several wrong tries, wait 15 minutes.',
                                  'ইমেইল বা পাসওয়ার্ড ভুল। কয়েকবার ভুল হলে ১৫ মিনিট অপেক্ষা করুন।'))
        return log_in_page(request, email=email)
    login(request, user, backend='accounts.backends.EmailOrPhoneBackend')
    request.session.set_expiry(MONTH if request.POST.get('remember') else 0)
    back = request.GET.get('next', '')
    return redirect(back if back.startswith('/admin/') and url_has_allowed_host_and_scheme(back, None) else 'manage_home')


@require_POST
def log_out(request):
    logout(request)
    return redirect('manage_login')


def manifest(request):
    name = t('Clinic admin', 'ক্লিনিক এডমিন')
    return JsonResponse({
        'id': '/admin/', 'name': f"{name}, Professor's Vet & Pet Care", 'short_name': name, 'start_url': '/admin/', 'scope': '/admin/',
        'display': 'standalone', 'background_color': '#f8fafc', 'theme_color': '#065f46', 'lang': 'bn' if is_bangla() else 'en',
        'icons': [{'src': static(f'images/admin-{size}.png'), 'sizes': f'{size}x{size}', 'type': 'image/png', 'purpose': purpose}
                  for size in (192, 512) for purpose in ('any', 'maskable')],
    }, content_type='application/manifest+json')


def worker(request):
    """Nothing of the admin is ever stored on the device. Offline it only says so."""
    return HttpResponse(_WORKER.replace('OFFLINE', json.dumps(
        '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Offline</title>'
        '<p style="font:16px system-ui;padding:2rem;line-height:1.6">ইন্টারনেট নেই। সংযোগ এলে আবার চেষ্টা করুন।<br>'
        'No internet. Try again when you are connected.<br><br><a href="/admin/">আবার চেষ্টা করুন / Try again</a>',
        ensure_ascii=False)), content_type='application/javascript; charset=utf-8')


_WORKER = '''self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (event) => event.waitUntil(self.clients.claim()));
self.addEventListener('fetch', (event) => {
    if (event.request.mode !== 'navigate') return;
    event.respondWith(fetch(event.request).catch(() => new Response(OFFLINE, {headers: {'Content-Type': 'text/html; charset=utf-8'}})));
});
self.addEventListener('push', (event) => {
    const note = event.data ? event.data.json() : {};
    event.waitUntil(self.registration.showNotification(note.title || "Professor's Vet & Pet Care", {
        body: note.body || '', icon: '/static/images/admin-192.png', data: note.url || '/admin/messages/'}));
});
self.addEventListener('notificationclick', (event) => {
    event.notification.close();
    event.waitUntil(self.clients.matchAll({type: 'window'}).then((open) => {
        const window = open.find((one) => new URL(one.url).pathname.startsWith('/admin/'));
        return window ? window.focus().then(() => window.navigate(event.notification.data)) : self.clients.openWindow(event.notification.data);
    }));
});
'''


def device_page(request):
    return render(request, 'manage/device.html', {'active': 'device', 'push_key': public_key(), 'words': {
        'on': t('Turn on notifications', 'নোটিফিকেশন চালু করুন'), 'off': t('Turn off on this device', 'এই ডিভাইসে বন্ধ করুন'),
        'done': t('Done. News will show on this device.', 'হয়ে গেছে। খবর এই ডিভাইসে আসবে।'),
        'ask': t('The browser did not get your permission. Press the icon beside the address, allow notifications, then try again.', 'ব্রাউজার অনুমতি পায়নি। ঠিকানার পাশের আইকনে চাপ দিয়ে নোটিফিকেশনের অনুমতি দিন, তারপর আবার চেষ্টা করুন।'),
        'failed': t('The browser could not connect to its notification service. Check the internet and try again.', 'ব্রাউজার তার নোটিফিকেশন সেবার সাথে যুক্ত হতে পারেনি। ইন্টারনেট দেখে আবার চেষ্টা করুন।'),
        'blocked': t('Notifications are blocked for this site. Allow them in the browser settings.', 'এই সাইটের নোটিফিকেশন বন্ধ করা আছে। ব্রাউজারের সেটিংস থেকে অনুমতি দিন।'),
        'missing': t('This browser cannot show notifications. On an iPhone, install the admin first.', 'এই ব্রাউজারে নোটিফিকেশন আসে না। আইফোনে আগে এডমিন নামিয়ে নিন।')}})


@require_POST
def notify(request):
    try:
        sent = json.loads(request.body)
        values = {'endpoint': str(sent['endpoint']), 'p256dh': str(sent['keys']['p256dh']), 'auth': str(sent['keys']['auth'])}
    except (ValueError, KeyError, TypeError):
        return JsonResponse({}, status=400)
    if not values['endpoint'].startswith('https://') or len(values['endpoint']) > 1000 or max(len(values['p256dh']), len(values['auth'])) > 100:
        return JsonResponse({}, status=400)
    Browser.objects.update_or_create(endpoint=values.pop('endpoint'), defaults={
        **values, 'user': request.user, 'language': 'bn' if is_bangla() else 'en'})
    return JsonResponse({}, status=201)


@require_POST
def notify_off(request):
    try:
        endpoint = str(json.loads(request.body)['endpoint'])
    except (ValueError, KeyError, TypeError):
        return JsonResponse({}, status=400)
    Browser.objects.filter(user=request.user, endpoint=endpoint).delete()
    return JsonResponse({})
