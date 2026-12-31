from django.urls import path

from . import views

urlpatterns = [
    path('', views.inbox_page, name='inbox'),
    path('photo/<int:pk>/', views.photo, name='inbox_photo'),
    path('count/', views.count, name='inbox_count'),
]
