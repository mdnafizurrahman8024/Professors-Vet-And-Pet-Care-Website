from django.urls import path, re_path

from . import views

urlpatterns = [
    path('', views.dashboard, name='manage_home'),
    path('clinic/', views.clinic, name='manage_clinic'),
    path('orders/', views.orders, name='manage_orders'),
    path('orders/<int:pk>/', views.order_detail, name='manage_order'),
    re_path(r'^orders/(?P<pk>\d+)/(?P<kind>prescription|proof)/$', views.order_file, name='manage_order_file'),
    path('payments/', views.payment_list, name='manage_payments'),
    path('payments/<str:kind>/<int:pk>/', views.payment_decide, name='manage_payment'),
    path('visits/', views.visits, name='manage_visits'),
    path('visits/new/', views.visit_form, name='manage_visit_new'),
    path('visits/<int:pk>/', views.visit_form, name='manage_visit'),
    path('visits/<int:pk>/vaccine/', views.visit_vaccine, name='manage_visit_vaccine'),
    path('visits/<int:pk>/answer/', views.visit_answer, name='manage_visit_answer'),
    path('messages/', views.inbox, name='manage_inbox'),
    path('messages/<int:user_id>/', views.talk, name='manage_talk'),
    path('results/research.csv', views.research_file, name='manage_research'),
    path('sale/', views.sale, name='manage_sale'),
    path('results/', views.results_page, name='manage_results'),
    path('booking/', views.booking_settings, name='manage_booking'),
    path('<slug:section>/', views.item_list, name='manage_list'),
    path('<slug:section>/new/', views.item_form, name='manage_new'),
    path('<slug:section>/<int:pk>/', views.item_form, name='manage_edit'),
    path('<slug:section>/<int:pk>/delete/', views.item_delete, name='manage_delete'),
]
