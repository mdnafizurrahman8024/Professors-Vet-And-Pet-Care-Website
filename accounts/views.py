from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db.models import Sum
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST
from rest_framework.authtoken.models import Token
from .models import CustomUser, Pet
from .forms import UserRegistrationForm, UserLoginForm, UserProfileForm, PetForm
from .backends import EmailOrPhoneBackend
from .codes import check_code, email_proven, find_user, reset_password, send_code
from .google import google_user
from .privacy import delete_account
from core.templatetags.clinic import t
from appointments.care import usual_vaccines
from appointments.models import Appointment, Vaccine
from appointments.reminders import add_vaccine
from appointments.services import BookingError, visits_of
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
        form = UserRegistrationForm(request.POST, request.FILES)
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
                last_name=last_name,
                avatar=form.cleaned_data['avatar'],
            )

            login(request, user, backend='accounts.backends.EmailOrPhoneBackend')

            messages.success(request, t('Your account is ready.', 'আপনার অ্যাকাউন্ট তৈরি হয়েছে।'))
            
            # If user came from checkout or appointment, redirect back
            next_url = safe_next(request, 'user_dashboard')
            return redirect(next_url)
    else:
        form = UserRegistrationForm()

    return render(request, 'accounts/register.html', {'form': form, 'next': safe_next(request, '')})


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

                return redirect(next_url if next_url else 'home')
            else:
                messages.error(request, t('Wrong email, phone or password. After several wrong tries, wait 15 minutes.',
                                          'ইমেইল, ফোন বা পাসওয়ার্ড ভুল। কয়েকবার ভুল হলে ১৫ মিনিট অপেক্ষা করুন।'))
    else:
        form = UserLoginForm()

    return render(request, 'accounts/login.html', {'form': form, 'next': next_url})


def logout_view(request):
    logout(request)
    messages.info(request, t('You are logged out.', 'আপনি লগ আউট করেছেন।'))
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
    pets = Pet.objects.filter(owner=user).prefetch_related('vaccines').order_by('-created_at')
    for pet in pets:
        pet.usual_vaccines = usual_vaccines(pet.species)
    appointments = visits_of(user)
    orders = Order.objects.filter(user=user).prefetch_related('items').order_by('-created_at')
    if request.method == 'POST' and 'change_photo' in request.POST:
        try:
            user.avatar = check_upload(request.FILES.get('avatar')) or user.avatar
            user.save(update_fields=['avatar', 'updated_at'])
        except PricingError as error:
            messages.error(request, str(error))
        return redirect(f'/accounts/dashboard/?tab={active_tab}')

    if request.method == 'POST' and 'pet_photo' in request.POST:
        pet = get_object_or_404(Pet, owner=user, pk=request.POST['pet_photo'] if request.POST['pet_photo'].isdigit() else 0)
        try:
            pet.photo = check_upload(request.FILES.get('photo')) or pet.photo
            pet.save(update_fields=['photo'])
        except PricingError as error:
            messages.error(request, str(error))
        return redirect('/accounts/dashboard/?tab=pets')

    # Profile Update handling
    if request.method == 'POST' and 'update_profile' in request.POST:
        profile_form = UserProfileForm(request.POST, request.FILES, instance=user)
        if profile_form.is_valid():
            profile_form.save()
            messages.success(request, t('Your profile is saved.', 'আপনার প্রোফাইল সেভ হয়েছে।'))
            return redirect('/accounts/dashboard/?tab=profile')
    else:
        profile_form = UserProfileForm(instance=user)

    # Password Change handling
    if request.method == 'POST' and 'change_password' in request.POST:
        current_p = request.POST.get('current_password')
        new_p = request.POST.get('new_password')
        confirm_p = request.POST.get('confirm_password')

        if user.has_usable_password() and not user.check_password(current_p or ''):
            messages.error(request, t('The current password is wrong.', 'এখনকার পাসওয়ার্ড ভুল।'))
        elif new_p != confirm_p:
            messages.error(request, t('The two new passwords are different.', 'দুইটি নতুন পাসওয়ার্ড মিলছে না।'))
        elif password_problem(new_p, user):
            messages.error(request, password_problem(new_p, user))
        else:
            user.set_password(new_p)
            user.save()
            update_session_auth_hash(request, user)
            Token.objects.filter(user=user).delete()  # signs out the app on every phone
            messages.success(request, t('Your password is changed.', 'পাসওয়ার্ড বদলানো হয়েছে।'))
            return redirect('/accounts/dashboard/?tab=security')

    pet_form = PetForm()

    return render(request, 'accounts/dashboard.html', {
        'profile_form': profile_form,
        'pet_form': pet_form,
        'pets': pets,
        'appointments': appointments,
        'orders': orders,
        'active_tab': active_tab,
        'history': customer_history(user), 'verifying': 'verify' in request.GET,
    })


@login_required
def add_pet_view(request):
    if request.method == 'POST':
        form = PetForm(request.POST, request.FILES)
        if form.is_valid():
            pet = form.save(commit=False)
            pet.owner = request.user
            pet.save()
            messages.success(request, t(f'{pet.name} is added.', f'{pet.name}-কে যোগ করা হয়েছে।'))
        else:
            messages.error(request, t('Please check the details of your pet.', 'প্রাণীর তথ্যগুলো আবার দেখে নিন।'))
    return redirect('/accounts/dashboard/?tab=pets')


@login_required
def delete_pet_view(request, pet_id):
    pet = get_object_or_404(Pet, id=pet_id, owner=request.user)
    pet_name = pet.name
    pet.delete()
    messages.info(request, t(f'{pet_name} is removed.', f'{pet_name}-এর তথ্য মুছে গেছে।'))
    return redirect('/accounts/dashboard/?tab=pets')


@login_required
@require_POST
def add_vaccine_view(request):
    pet = get_object_or_404(Pet, pk=request.POST.get('pet') or 0, owner=request.user)
    try:
        add_vaccine(request.POST, user=request.user, pet=pet)
        messages.success(request, t('Saved. We will remind you before the next date.', 'সেভ হয়েছে। পরের তারিখের আগে মনে করিয়ে দেব।'))
    except BookingError as error:
        messages.error(request, str(error))
    return redirect('/accounts/dashboard/?tab=pets')


@login_required
@require_POST
def delete_vaccine_view(request, pk):
    get_object_or_404(Vaccine, pk=pk, user=request.user, by_clinic=False).delete()
    return redirect('/accounts/dashboard/?tab=pets')


@login_required
@require_POST
def choices_view(request):
    """Reminders, and consent for research. Both can be changed at any time."""
    request.user.reminders_on = 'reminders_on' in request.POST
    request.user.research_ok = 'research_ok' in request.POST
    request.user.save(update_fields=['reminders_on', 'research_ok', 'updated_at'])
    messages.success(request, t('Saved.', 'সেভ হয়েছে।'))
    return redirect('/accounts/dashboard/?tab=security')


@login_required
@require_POST
def delete_account_view(request):
    try:
        delete_account(request.user, request.POST.get('proof'))
    except PricingError as error:
        messages.error(request, str(error))
        return redirect('/accounts/dashboard/?tab=security')
    logout(request)
    messages.info(request, t('Your account is deleted.', 'আপনার অ্যাকাউন্ট মুছে গেছে।'))
    return redirect('home')


def password_problem(password, user):
    try:
        validate_password(password or '', user)
    except ValidationError as error:
        return error.messages[0]
    return ''


def _sign_in(request, user, remember=True):
    login(request, user, backend='accounts.backends.EmailOrPhoneBackend')
    request.session.set_expiry(60 * 60 * 24 * 30 if remember else 0)


def _password_gone(request):
    messages.info(request, t(
        'You confirmed your email. For safety the old password was removed. You can set a new one in your profile.',
        'আপনার ইমেইল নিশ্চিত হয়েছে। নিরাপত্তার জন্য আগের পাসওয়ার্ড মুছে গেছে। প্রোফাইলে নতুন পাসওয়ার্ড দিতে পারবেন।'))


def _code_page(request, purpose):
    """Two steps on one page: ask for a code, then type it. Everyone gets the same answers."""
    next_url = safe_next(request, 'user_dashboard')
    credential = request.POST.get('credential', '').strip()[:254]
    step = 'ask'
    if request.method == 'POST':
        user = find_user(credential)
        try:
            if 'have_code' in request.POST:
                step = 'enter'  # the clinic gave them one on the phone
            elif 'code' not in request.POST:
                send_code(user, purpose)
                step = 'enter'
            else:
                step = 'enter'
                new = request.POST.get('new_password', '')
                if purpose == 'RESET' and password_problem(new, None):
                    raise PricingError(password_problem(new, None))
                if purpose == 'LOGIN':
                    check_code(user, purpose, request.POST['code'])
                else:
                    reset_password(user, request.POST['code'], new)
                    messages.success(request, t('Your new password is saved.', 'নতুন পাসওয়ার্ড সেভ হয়েছে।'))
                if purpose == 'LOGIN' and email_proven(user):
                    _password_gone(request)
                _sign_in(request, user, request.POST.get('remember_me') == 'on')
                return redirect(next_url)
        except PricingError as error:
            messages.error(request, str(error))
    return render(request, 'accounts/code.html', {
        'step': step, 'credential': credential, 'by_clinic': 'have_code' in request.POST or 'by_clinic' in request.POST, 'is_reset': purpose == 'RESET', 'next': safe_next(request, '')})


def password_reset_view(request):
    return _code_page(request, 'RESET')


def code_login_view(request):
    return redirect('user_dashboard') if request.user.is_authenticated else _code_page(request, 'LOGIN')


@require_POST
def google_login_view(request):
    try:
        user = google_user(request.POST.get('credential'))
    except PricingError as error:
        messages.error(request, str(error))
        return redirect('manage_login' if safe_next(request, '').startswith('/admin/') else 'login')
    _sign_in(request, user)
    if safe_next(request, '').startswith('/admin/'):
        return redirect(safe_next(request, 'manage_home'))
    if not user.has_usable_password() and not user.phone:
        messages.info(request, t('Add your phone number, so the clinic can call you.',
                                 'আপনার ফোন নম্বর যোগ করুন, যাতে ক্লিনিক কল করতে পারে।'))
    return redirect(safe_next(request, 'user_dashboard'))


@login_required
@require_POST
def verify_email_view(request):
    try:
        if request.POST.get('code'):
            check_code(request.user, 'VERIFY', request.POST['code'])
            CustomUser.objects.filter(pk=request.user.pk).update(is_verified=True)
            messages.success(request, t('Your email is confirmed.', 'আপনার ইমেইল নিশ্চিত হয়েছে।'))
            return redirect('user_dashboard')
        send_code(request.user, 'VERIFY')
        messages.info(request, t('We emailed you a code. Type it below.', 'ইমেইলে একটি কোড পাঠিয়েছি। নিচে লিখুন।'))
    except PricingError as error:
        messages.error(request, str(error))
    return redirect('/accounts/dashboard/?tab=profile&verify=1')
