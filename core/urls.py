from django.urls import path
from . import search, views

urlpatterns = [
    path('', views.home, name='home'),
    path('privacy/', views.privacy, name='privacy'),
    path('location/', views.location, name='location'),
    path('robots.txt', search.robots, name='robots'),
    path('sitemap.xml', search.sitemap, name='sitemap'),
    path('health/', views.health, name='health'),
]
