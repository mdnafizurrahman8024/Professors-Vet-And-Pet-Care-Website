from django.urls import path, include, re_path
from django.conf import settings
from django.views.generic import RedirectView
from django.views.static import serve

from appointments.care import visit_file
from appointments.prescription import prescription
from results.views import results_page
from shop.slips import payment_slip

urlpatterns = [
    path('admin/', include('manage_panel.urls')),
    path('i18n/', include('django.conf.urls.i18n')),
    path('', include('core.urls')),
    path('accounts/', include('accounts.urls')),
    path('appointments/', include('appointments.urls')),
    path('gallery/', include('gallery.urls')),
    path('shop/', include('shop.urls')),
    path('news/', include('news.urls')),
    path('community/', include('community.urls')),
    path('messages/', include('inbox.urls')),
    path('results/', results_page, name='results'),
    path('slip/<str:token>/', payment_slip, name='payment_slip'),
    path('prescription/<str:token>/', prescription, name='prescription'),
    path('visit-file/<str:token>/', visit_file, name='visit_file'),
    # The admin's address before January 2027
    re_path(r'^manage/(?P<rest>.*)$', RedirectView.as_view(url='/admin/%(rest)s', query_string=True)),
    path('api/v1/', include('api.urls')),
    
    # Serve the root-scoped service worker so it can control the full website.
    re_path(r'^(?P<path>sw\.js)$', serve, {'document_root': settings.BASE_DIR / 'static'}),

    # Production-ready media file serving for Cloud Platforms (Render, Railway, PythonAnywhere)
    re_path(r'^media/(?P<path>.*)$', serve, {'document_root': settings.MEDIA_ROOT}),
]
