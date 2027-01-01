from django.urls import path
from . import views

urlpatterns = [
    path('', views.home, name='home'),
    path('privacy/', views.privacy, name='privacy'),
    path('location/', views.location, name='location'),
    path('health/', views.health, name='health'),
]
