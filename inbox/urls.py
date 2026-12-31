from django.urls import path

from . import views

urlpatterns = [
    path('', views.inbox_page, name='inbox'),
    path('count/', views.count, name='inbox_count'),
]
