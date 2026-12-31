from django.contrib import admin
from django.urls import path, include, re_path
from django.conf import settings
from django.views.static import serve

from accounts.admin_access import is_clinic_admin
from appointments.prescription import prescription
from results.views import results_page
from shop.slips import payment_slip

# Customize Django Admin Header and Title for Professor's Vet Care
admin.site.site_header = "Professor's Vet & Pet Care Admin Panel"
admin.site.has_permission = lambda request: is_clinic_admin(request.user)
admin.site.site_title = "Professor's Vet Care Admin"
admin.site.index_title = "Clinic & E-Commerce Management"

urlpatterns = [
    path('admin/', admin.site.urls),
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
    path('manage/', include('manage_panel.urls')),
    path('api/v1/', include('api.urls')),
    
    # Serve the root-scoped service worker so it can control the full website.
    re_path(r'^(?P<path>sw\.js)$', serve, {'document_root': settings.BASE_DIR / 'static'}),

    # Production-ready media file serving for Cloud Platforms (Render, Railway, PythonAnywhere)
    re_path(r'^media/(?P<path>.*)$', serve, {'document_root': settings.MEDIA_ROOT}),
]
