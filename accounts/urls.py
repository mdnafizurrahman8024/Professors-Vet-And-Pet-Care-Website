from django.urls import path
from django.contrib.auth.views import PasswordResetConfirmView
from . import views

urlpatterns = [
    path('register/', views.register_view, name='register'),
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),
    path('dashboard/', views.dashboard_view, name='user_dashboard'),
    path('pets/add/', views.add_pet_view, name='add_pet'),
    path('pets/delete/<int:pet_id>/', views.delete_pet_view, name='delete_pet'),
    path('vaccines/add/', views.add_vaccine_view, name='add_vaccine'),
    path('vaccines/<int:pk>/delete/', views.delete_vaccine_view, name='delete_vaccine'),
    path('choices/', views.choices_view, name='account_choices'),
    path('delete/', views.delete_account_view, name='delete_account'),
    path('password-reset/', views.password_reset_view, name='password_reset'),
    path('code/', views.code_login_view, name='code_login'),
    path('google/', views.google_login_view, name='google_login'),
    path('verify/', views.verify_email_view, name='verify_email'),
    path('reset/<uidb64>/<token>/', PasswordResetConfirmView.as_view(
        template_name='accounts/password_reset_confirm.html', success_url='/accounts/login/'), name='password_reset_confirm'),
]
