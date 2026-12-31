from django.urls import include, path, re_path
from rest_framework.routers import SimpleRouter

from . import inbox, public, staff

router = SimpleRouter()
for name, view in {
    'products': staff.ProductViewSet, 'categories': staff.CategoryViewSet, 'offers': staff.OfferViewSet,
    'news': staff.NewsViewSet, 'cases': staff.CaseViewSet, 'payment-methods': staff.PaymentMethodViewSet,
    'closed-dates': staff.ClosedDateViewSet, 'schedule': staff.ScheduleViewSet, 'orders': staff.OrderViewSet,
    'appointments': staff.AppointmentViewSet, 'services': staff.ServiceViewSet, 'reviews': staff.ReviewViewSet,
    'case-categories': staff.CaseCategoryViewSet,
}.items():
    router.register(name, view, basename=f'staff-{name}')

urlpatterns = [
    path('bootstrap/', public.bootstrap),
    path('slots/', public.slots),
    path('auth/login/', public.login),
    path('auth/register/', public.register),
    path('auth/code/', public.ask_code),
    path('auth/code/login/', public.login_with_code),
    path('auth/code/reset/', public.reset_with_code),
    path('auth/google/', public.login_with_google),
    path('auth/logout/', public.logout),
    path('auth/password/', public.change_password),
    path('me/', public.me),
    path('me/device/', public.device),
    path('me/delete/', public.delete_me),
    path('me/vaccines/', public.vaccines),
    path('me/vaccines/<int:pk>/', public.vaccine_detail),
    path('me/verify/', public.verify_email),
    path('me/pets/', public.pets),
    path('inbox/', inbox.mine),
    path('inbox/count/', inbox.count),
    path('inbox/<int:pk>/photo/', inbox.photo),
    path('me/pets/<int:pk>/', public.pet_detail),
    path('me/appointments/', public.my_appointments),
    path('me/orders/', public.my_orders),
    path('me/orders/<str:order_number>/payment/', public.order_payment),
    re_path(r'^me/appointments/(?P<booking_id>[^/]+)/(?P<action>cancel|reschedule|payment|accept|decline)/$',
            public.appointment_action),
    path('appointments/', public.book),
    path('quote/', public.quote),
    path('orders/', public.create_order),
    path('track/', public.track),
    path('community/', public.community),
    path('community/<int:pk>/', public.review_delete),
    path('community/<int:pk>/like/', public.review_like),
    path('results/', public.results),
    path('staff/summary/', staff.summary),
    path('staff/results/', staff.results),
    path('staff/inbox/', inbox.clinic),
    path('staff/inbox/<int:user_id>/', inbox.talk),
    path('staff/diagnoses/', staff.diagnoses),
    path('staff/due/', staff.due),
    path('staff/vaccines/<int:pk>/', staff.vaccine),
    path('staff/clinic/', staff.clinic),
    path('staff/payments/', staff.payment_list),
    path('staff/payments/<str:kind>/<int:pk>/', staff.payment_decide),
    path('staff/', include(router.urls)),
]
