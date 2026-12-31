from django.urls import path

from . import views

urlpatterns = [
    path('', views.community_page, name='community'),
    path('<int:pk>/like/', views.like, name='review_like'),
    path('<int:pk>/delete/', views.delete, name='review_delete'),
]
