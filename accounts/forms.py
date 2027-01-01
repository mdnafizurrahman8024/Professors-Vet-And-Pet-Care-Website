from django import forms
from django.contrib.auth import authenticate
from django.core.exceptions import ValidationError
from django.contrib.auth.password_validation import validate_password
from .admin_access import is_admin_email
from .backends import clean_number, phone_variants
from .models import CustomUser, Pet

BAD_PHONE = 'Please check the phone number. It has 11 digits, such as 01712345678.'
NEED_ONE = 'Please give a phone number or an email.'
NEED_PHONE = 'Please give a phone or WhatsApp number.'
NEED_EMAIL = 'Please give an email.'


def missing_contact(user, phone, email):
    """A reminder needs both: an email may not go out, and then the clinic writes on WhatsApp. The clinic itself is exempt."""
    if user.is_staff:
        return []
    return [x for x in (not phone and ('phone', NEED_PHONE), not email and ('email', NEED_EMAIL)) if x]


def clean_photo(photo):
    """Photos only, under a random name, so the original file name is never published."""
    from shop.pricing import PricingError
    from shop.services import check_upload
    try:
        return check_upload(photo)
    except PricingError as error:
        raise ValidationError(str(error))


class UserRegistrationForm(forms.ModelForm):
    full_name = forms.CharField(
        max_length=150, 
        required=True, 
        widget=forms.TextInput(attrs={
            'class': 'w-full px-4 py-3 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-100 text-sm focus:ring-2 focus:ring-brand-500 focus:outline-none',
            'placeholder': 'Enter your full name'
        })
    )
    email = forms.EmailField(
        error_messages={'required': NEED_EMAIL},
        widget=forms.EmailInput(attrs={
            'class': 'w-full px-4 py-3 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-100 text-sm focus:ring-2 focus:ring-brand-500 focus:outline-none',
            'placeholder': 'name@example.com'
        })
    )
    phone = forms.CharField(
        error_messages={'required': NEED_PHONE},
        widget=forms.TextInput(attrs={
            'class': 'w-full px-4 py-3 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-100 text-sm focus:ring-2 focus:ring-brand-500 focus:outline-none',
            'placeholder': '+8801XXXXXXXXX'
        })
    )
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={
            'class': 'w-full px-4 py-3 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-100 text-sm focus:ring-2 focus:ring-brand-500 focus:outline-none',
            'placeholder': 'Create strong password (min 6 characters)'
        })
    )
    confirm_password = forms.CharField(
        widget=forms.PasswordInput(attrs={
            'class': 'w-full px-4 py-3 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-100 text-sm focus:ring-2 focus:ring-brand-500 focus:outline-none',
            'placeholder': 'Confirm password'
        })
    )

    avatar = forms.ImageField(required=False, widget=forms.FileInput(attrs={
        'accept': 'image/jpeg,image/png,image/webp', 'class': 'sr-only'}))

    class Meta:
        model = CustomUser
        fields = ['full_name', 'email', 'phone', 'password']

    def clean_avatar(self):
        return clean_photo(self.cleaned_data.get('avatar'))

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if CustomUser.objects.filter(email__iexact=email).exists():
            raise ValidationError("An account with this email already exists.")
        if is_admin_email(email):
            raise ValidationError("This email belongs to the clinic. Please use your own.")
        return email

    def clean_phone(self):
        phone = clean_number(self.cleaned_data['phone'])
        if not phone:
            raise ValidationError(BAD_PHONE)
        if CustomUser.objects.filter(phone__in=phone_variants(phone)).exists():
            raise ValidationError("An account with this phone number already exists.")
        return phone

    def clean(self):
        cleaned_data = super().clean()
        p1 = cleaned_data.get('password')
        p2 = cleaned_data.get('confirm_password')
        if p1 and p2 and p1 != p2:
            self.add_error('confirm_password', "Passwords do not match.")
        elif p1:
            try:
                validate_password(p1)
            except ValidationError as error:
                self.add_error('password', error)
        return cleaned_data


class UserLoginForm(forms.Form):
    login_credential = forms.CharField(
        label="Email or Phone Number",
        widget=forms.TextInput(attrs={
            'class': 'w-full px-4 py-3 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-100 text-sm focus:ring-2 focus:ring-brand-500 focus:outline-none',
            'placeholder': 'Enter your email or phone number'
        })
    )
    password = forms.CharField(
        label="Password",
        widget=forms.PasswordInput(attrs={
            'class': 'w-full px-4 py-3 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-100 text-sm focus:ring-2 focus:ring-brand-500 focus:outline-none',
            'placeholder': 'Enter your password'
        })
    )
    remember_me = forms.BooleanField(
        required=False,
        initial=True,
        widget=forms.CheckboxInput(attrs={
            'class': 'w-4 h-4 rounded text-brand-600 focus:ring-brand-500 border-slate-300 dark:border-slate-700'
        })
    )


class UserProfileForm(forms.ModelForm):
    class Meta:
        model = CustomUser
        fields = ['first_name', 'last_name', 'email', 'phone', 'address', 'city', 'avatar']
        widgets = {
            'first_name': forms.TextInput(attrs={'class': 'w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-sm'}),
            'last_name': forms.TextInput(attrs={'class': 'w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-sm'}),
            'email': forms.EmailInput(attrs={'class': 'w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-sm'}),
            'phone': forms.TextInput(attrs={'class': 'w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-sm'}),
            'address': forms.Textarea(attrs={'class': 'w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-sm', 'rows': 2}),
            'city': forms.TextInput(attrs={'class': 'w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-sm'}),
            'avatar': forms.FileInput(attrs={'class': 'w-full text-xs text-slate-500 file:mr-4 file:py-2 file:px-4 file:rounded-xl file:border-0 file:text-xs file:font-semibold file:bg-brand-50 file:text-brand-700 hover:file:bg-brand-100'}),
        }


    def clean_avatar(self):
        photo = self.cleaned_data.get('avatar')
        return clean_photo(photo) if 'avatar' in self.changed_data and photo else photo

    def clean_email(self):
        email = (self.cleaned_data.get('email') or '').strip().lower() or None
        if email != (self.initial.get('email') or '').lower():
            if is_admin_email(email):
                raise ValidationError("This email belongs to the clinic. Please use your own.")
            if is_admin_email(self.initial.get('email')):
                raise ValidationError("The admin email cannot be changed here, or the admin panel would lock you out.")
            self.instance.is_verified = False
        return email

    def clean_phone(self):
        phone = (self.cleaned_data.get('phone') or '').strip()
        if phone and phone != self.initial.get('phone'):
            phone = clean_number(phone)
            if not phone:
                raise ValidationError(BAD_PHONE)
        if phone and CustomUser.objects.filter(phone__in=phone_variants(phone)).exclude(pk=self.instance.pk).exists():
            raise ValidationError("Another account uses this phone number.")
        return phone or None

    def clean(self):
        cleaned_data = super().clean()
        for field, problem in missing_contact(self.instance, cleaned_data.get('phone'), cleaned_data.get('email')):
            if field not in self.errors:
                self.add_error(field, problem)
        return cleaned_data


class PetForm(forms.ModelForm):
    def clean_photo(self):
        photo = self.cleaned_data.get('photo')
        return clean_photo(photo) if 'photo' in self.changed_data and photo else photo

    class Meta:
        model = Pet
        fields = ['name', 'species', 'breed', 'breed_type', 'gender', 'age_years', 'age_months', 'weight_kg', 'medical_history', 'photo']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-sm', 'placeholder': "Pet's name"}),
            'species': forms.Select(attrs={'class': 'w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-sm'}),
            'breed': forms.TextInput(attrs={'class': 'w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-sm', 'placeholder': "e.g. Persian, German Shepherd, Local"}),
            'breed_type': forms.Select(attrs={'class': 'w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-sm'}),
            'gender': forms.Select(attrs={'class': 'w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-sm'}),
            'age_years': forms.NumberInput(attrs={'class': 'w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-sm', 'min': 0}),
            'age_months': forms.NumberInput(attrs={'class': 'w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-sm', 'min': 0, 'max': 11}),
            'weight_kg': forms.NumberInput(attrs={'class': 'w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-sm', 'step': '0.1', 'placeholder': "Weight in kg"}),
            'medical_history': forms.Textarea(attrs={'class': 'w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-sm', 'rows': 3, 'placeholder': "Vaccination history, past surgeries, known allergies..."}),
            'photo': forms.FileInput(attrs={'class': 'w-full text-xs text-slate-500 file:mr-4 file:py-2 file:px-4 file:rounded-xl file:border-0 file:text-xs file:font-semibold file:bg-brand-50 file:text-brand-700 hover:file:bg-brand-100'}),
        }
