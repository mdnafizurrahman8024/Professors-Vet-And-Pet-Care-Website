from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.utils.encoding import force_bytes
from django.utils.http import url_has_allowed_host_and_scheme, urlsafe_base64_encode
from django.db.models import Q, Sum
from django.urls import reverse
from .models import CustomUser, Pet
from .forms import UserRegistrationForm, UserLoginForm, UserProfileForm, PetForm
from .backends import EmailOrPhoneBackend, phone_variants
from appointments.models import Appointment
from shop.models import Order, OrderItem
from shop.pricing import PricingError
from shop.services import check_upload

def safe_next(request, fallback):
    """Only follow ?next= links that stay on this site."""
    url = request.GET.get('next', '')
    if url.startswith('/') and url_has_allowed_host_and_scheme(url, {request.get_host()}, request.is_secure()):
        return url
    return fallback


def register_view(request):
    if request.user.is_authenticated:
        return redirect('user_dashboard')

    if request.method == 'POST':
        form = UserRegistrationForm(request.POST)
        if form.is_valid():
            full_name = form.cleaned_data['full_name']
            email = form.cleaned_data['email']
            phone = form.cleaned_data['phone']
            password = form.cleaned_data['password']

            # Split name into first and last
            parts = full_name.strip().split(' ', 1)
            first_name = parts[0]
            last_name = parts[1] if len(parts) > 1 else ''

            user = CustomUser.objects.create_user(
                email=email,
                phone=phone,
                password=password,
                first_name=first_name,
                last_name=last_name
            )

            # Log the user in
            backend = EmailOrPhoneBackend()
            authenticated_user = backend.authenticate(request, username=email, password=password)
            if authenticated_user:
                login(request, authenticated_user, backend='accounts.backends.EmailOrPhoneBackend')

            messages.success(request, f"Welcome to Professor's Vet & Pet Care, {first_name}! Your account has been registered.")
            
            # If user came from checkout or appointment, redirect back
            next_url = safe_next(request, 'user_dashboard')
            return redirect(next_url)
    else:
        form = UserRegistrationForm()

    return render(request, 'accounts/register.html', {'form': form})


def login_view(request):
    if request.user.is_authenticated:
        return redirect('user_dashboard')

    next_url = safe_next(request, 'user_dashboard')

    if request.method == 'POST':
        form = UserLoginForm(request.POST)
        if form.is_valid():
            login_credential = form.cleaned_data['login_credential']
            password = form.cleaned_data['password']
            remember_me = form.cleaned_data['remember_me']

            backend = EmailOrPhoneBackend()
            user = backend.authenticate(request, username=login_credential, password=password)

            if user is not None:
                login(request, user, backend='accounts.backends.EmailOrPhoneBackend')
                
                # Remember Me handling: 30 days vs session close
                if remember_me:
                    request.session.set_expiry(60 * 60 * 24 * 30) # 30 days
                else:
                    request.session.set_expiry(0) # Closes when browser exits

                messages.success(request, "You are logged in.")
                return redirect(next_url if next_url else 'home')
            else:
                messages.error(request, "Wrong email/phone or password. After several wrong tries, wait 15 minutes.")
    else:
        form = UserLoginForm()

    return render(request, 'accounts/login.html', {'form': form, 'next': next_url})


def logout_view(request):
    logout(request)
    messages.info(request, "You have been logged out securely. See you soon!")
    return redirect('home')


def customer_history(user):
    """What this person has received from the clinic so far."""
    done = Appointment.objects.filter(user=user, status='COMPLETED')
    orders = Order.objects.filter(user=user).exclude(status='CANCELLED')
    return {
        'visits': done.filter(kind='VISIT').count(), 'surgeries': done.filter(kind='SURGERY').count(),
        'items': OrderItem.objects.filter(order__in=orders).aggregate(n=Sum('quantity'))['n'] or 0,
        'paid': (orders.filter(payment_status='PAID').aggregate(n=Sum('total_amount'))['n'] or 0)
        + (Appointment.objects.filter(user=user, payment_status='PAID').aggregate(n=Sum('consultation_fee'))['n'] or 0),
    }


@login_required
def dashboard_view(request):
    user = request.user
    active_tab = request.GET.get('tab', 'profile')

    # Fetch user data
    pets = Pet.objects.filter(owner=user).order_by('-created_at')
    appointments = Appointment.objects.filter(user=user).order_by('-appointment_date', '-appointment_time')
    orders = Order.objects.filter(user=user).prefetch_related('items').order_by('-created_at')
    if request.method == 'POST' and 'change_photo' in request.POST:
        try:
            user.avatar = check_upload(request.FILES.get('avatar')) or user.avatar
            user.save(update_fields=['avatar', 'updated_at'])
        except PricingError as error:
            messages.error(request, str(error))
        return redirect(f'/accounts/dashboard/?tab={active_tab}')

    # Profile Update handling
    if request.method == 'POST' and 'update_profile' in request.POST:
        profile_form = UserProfileForm(request.POST, request.FILES, instance=user)
        if profile_form.is_valid():
            profile_form.save()
            messages.success(request, "Your profile details have been updated successfully.")
            return redirect('/accounts/dashboard/?tab=profile')
    else:
        profile_form = UserProfileForm(instance=user)

    # Password Change handling
    if request.method == 'POST' and 'change_password' in request.POST:
        current_p = request.POST.get('current_password')
        new_p = request.POST.get('new_password')
        confirm_p = request.POST.get('confirm_password')

        if not user.check_password(current_p):
            messages.error(request, "Current password was incorrect.")
        elif new_p != confirm_p:
            messages.error(request, "New passwords do not match.")
        elif password_problem(new_p, user):
            messages.error(request, password_problem(new_p, user))
        else:
            user.set_password(new_p)
            user.save()
            update_session_auth_hash(request, user)
            messages.success(request, "Your password has been changed successfully!")
            return redirect('/accounts/dashboard/?tab=security')

    pet_form = PetForm()

    return render(request, 'accounts/dashboard.html', {
        'profile_form': profile_form,
        'pet_form': pet_form,
        'pets': pets,
        'appointments': appointments,
        'orders': orders,
        'active_tab': active_tab,
        'history': customer_history(user),
    })


@login_required
def add_pet_view(request):
    if request.method == 'POST':
        form = PetForm(request.POST, request.FILES)
        if form.is_valid():
            pet = form.save(commit=False)
            pet.owner = request.user
            pet.save()
            messages.success(request, f"Pet '{pet.name}' added to your profile!")
        else:
            messages.error(request, "Please check the pet details submitted.")
    return redirect('/accounts/dashboard/?tab=pets')


@login_required
def delete_pet_view(request, pet_id):
    pet = get_object_or_404(Pet, id=pet_id, owner=request.user)
    pet_name = pet.name
    pet.delete()
    messages.info(request, f"Pet profile for '{pet_name}' has been removed.")
    return redirect('/accounts/dashboard/?tab=pets')


def password_problem(password, user):
    try:
        validate_password(password or '', user)
    except ValidationError as error:
        return error.messages[0]
    return ''


def password_reset_view(request):
    """Email a one-time link. The account only changes for someone who can read that inbox."""
    can_email = bool(settings.EMAIL_HOST)
    if request.method == 'POST' and can_email:
        credential = request.POST.get('credential', '').strip()
        user = CustomUser.objects.filter(
            Q(email__iexact=credential) | Q(phone__in=phone_variants(credential)), is_active=True).first()
        if user and user.email:
            link = request.build_absolute_uri(reverse('password_reset_confirm', kwargs={
                'uidb64': urlsafe_base64_encode(force_bytes(user.pk)),
                'token': default_token_generator.make_token(user)}))
            send_mail(
                "Reset your password - Professor's Vet & Pet Care",
                f'Open this link to choose a new password:\n\n{link}\n\n'
                'If you did not ask for this, ignore this email.',
                None, [user.email], fail_silently=True)
        # Same answer either way, so nobody can find out who has an account.
        messages.success(request, 'If an account matches, we have emailed a reset link.')
        return redirect('login')
    return render(request, 'accounts/password_reset.html', {'can_email': can_email})
