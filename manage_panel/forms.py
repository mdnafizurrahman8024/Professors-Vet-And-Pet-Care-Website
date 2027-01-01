from django import forms
from django.db import transaction
from django.utils import timezone

from accounts.models import CustomUser
from appointments.models import ClosedDate, DoctorSchedule, Service
from community.models import Review
from core.bilingual import Bilingual, keep_bangla
from core.models import ClinicInfo, NoticeOffer
from gallery.models import SurgeryCase, SurgeryCategory
from news.models import NewsPost
from ledger.models import Entry
from shop.models import Category, PaymentMethod, Product
from shop.pricing import PricingError
from shop.services import check_upload, restock

INPUT = ('w-full px-3 py-2.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 '
         'text-sm focus:outline-none focus:ring-2 focus:ring-brand-600')
CHECK = 'w-5 h-5 rounded border-slate-300 text-brand-600 focus:ring-brand-600'


class PanelForm(forms.ModelForm):
    """Gives every field the panel's look, proper date and time pickers, and a Bangla box under each text that has one.
    Fields that are not in MAIN wait behind "More details"."""
    MAIN = None

    def main_fields(self):
        return [box for box in self.visible_fields() if self._is_main(box)]

    def more_fields(self):
        return [box for box in self.visible_fields() if not self._is_main(box)]

    def more_has_errors(self):
        return any(box.errors for box in self.more_fields())

    def _is_main(self, box):
        # Something that must be filled in is never hidden, unless it already has a value to start from.
        return (self.MAIN is None or box.name.removeprefix('bn_') in self.MAIN
                or box.field.required and box.field.initial in (None, ''))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bangla = [name for name in self.fields if issubclass(self._meta.model, Bilingual) and name in self._meta.model.BANGLA]
        for name in self._bangla:
            english = self.fields[name]
            long = isinstance(english.widget, forms.Textarea)
            self.fields[f'bn_{name}'] = forms.CharField(
                label=f'{english.label} (in Bangla)', required=False, initial=self.instance.bangla.get(name, ''),
                max_length=self._meta.model._meta.get_field(name).max_length,
                widget=(forms.Textarea if long else forms.TextInput)(attrs={'placeholder': 'Leave empty to show the English text', 'lang': 'bn'}))
        self.order_fields([box for name in self.fields if not name.startswith('bn_')
                           for box in ((name, f'bn_{name}') if name in self._bangla else (name,))])
        for field in self.fields.values():
            if isinstance(field, forms.DateTimeField):
                field.widget = forms.DateTimeInput(attrs={'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M')
            elif isinstance(field, forms.DateField):
                field.widget = forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d')
            elif isinstance(field, forms.TimeField):
                field.widget = forms.TimeInput(attrs={'type': 'time'}, format='%H:%M')
            widget = field.widget
            if isinstance(widget, forms.CheckboxSelectMultiple):
                continue
            widget.attrs['class'] = CHECK if isinstance(widget, forms.CheckboxInput) else INPUT
            if isinstance(widget, forms.Textarea):
                widget.attrs['rows'] = 4

    def _post_clean(self):
        super()._post_clean()
        if self._bangla:
            self.instance.bangla = keep_bangla(
                self.instance, {name: self.cleaned_data.get(f'bn_{name}') for name in self._bangla}, self.instance.bangla)


class WithType(PanelForm):
    """The kind of a product or a photo is picked, or written right here when it is new."""
    new_type = forms.CharField(max_length=100, required=False, label='Or write a new type',
                               widget=forms.TextInput(attrs={'placeholder': 'Leave empty when it is in the list'}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['category'].required = False
        self.fields['category'].label = 'Type'
        self.fields['category'].empty_label = 'Choose'
        names = [name for name in self.fields if name != 'new_type']
        names.insert(names.index('category') + 1, 'new_type')
        self.order_fields(names)

    def clean(self):
        data = super().clean()
        name = ' '.join((data.get('new_type') or '').split())
        types = self._meta.model._meta.get_field('category').related_model
        if name and not self.errors:
            # A name that is already there is used again, not made twice.
            data['category'] = types.objects.filter(name__iexact=name).first() or types(name=name)
        elif not name and not data.get('category') and 'category' not in self.errors:
            self.add_error('category', 'Choose a type, or write a new one.')
        return data

    def _post_clean(self):
        kind = self.cleaned_data.get('category')
        if not self.errors and kind and kind.pk is None:
            kind.save()
        super()._post_clean()


class ProductForm(WithType):
    MAIN = ('name', 'category', 'new_type', 'image', 'price', 'stock_quantity', 'short_description', 'discount_price')
    # The stock when this page was opened, so a sale made meanwhile is not lost.
    stock_seen = forms.IntegerField(widget=forms.HiddenInput, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['description'].required = False
        self.fields['stock_seen'].initial = self.instance.stock_quantity if self.instance.pk else None

    @transaction.atomic
    def save(self, commit=True):
        seen = self.cleaned_data.get('stock_seen')
        if self.instance.pk and seen is not None:
            self.instance.stock_quantity = restock(self.instance.pk, seen, self.cleaned_data['stock_quantity'])
        return super().save(commit)

    class Meta:
        model = Product
        fields = ['name', 'category', 'image', 'price', 'discount_price', 'stock_quantity', 'short_description',
                  'target_pet', 'description', 'manufacturer', 'expiry_date', 'video_url',
                  'is_prescription_required', 'is_active', 'is_featured', 'sku']
        labels = {'discount_price': 'Sale price (optional)', 'short_description': 'Brief description',
                  'description': 'Full details', 'stock_quantity': 'Stock', 'is_active': 'Show in the shop',
                  'is_featured': 'Show on the home page', 'manufacturer': 'Brand',
                  'is_prescription_required': 'Needs a prescription', 'sku': 'Stock code (SKU)'}


class CategoryForm(PanelForm):
    class Meta:
        model = Category
        fields = ['name', 'description', 'image']


class OfferForm(PanelForm):
    MAIN = ('title', 'content', 'image', 'start_date', 'end_date', 'discount_percentage', 'products')

    class Meta:
        model = NoticeOffer
        fields = ['title', 'content', 'image', 'start_date', 'end_date', 'discount_percentage', 'products',
                  'category', 'discount_amount', 'offer_price', 'badge_type', 'badge_text',
                  'discount_code', 'min_order_amount', 'video_url', 'link_url', 'priority',
                  'is_active', 'is_banner', 'is_marquee']
        labels = {'content': 'Brief description', 'badge_type': 'Type', 'badge_text': 'Label',
                  'start_date': 'Starts', 'end_date': 'Ends', 'discount_percentage': 'Percent off',
                  'discount_amount': 'Amount off (৳)', 'offer_price': 'Offer price (৳)',
                  'products': 'For these products', 'category': 'Or for a whole category',
                  'discount_code': 'Coupon code (optional)', 'min_order_amount': 'Minimum order (৳)',
                  'is_banner': 'Show on the home page', 'is_marquee': 'Show in the top bar'}
        help_texts = {'discount_code': 'With a code, customers type it at checkout. '
                                       'Without one, the price drops automatically.',
                      'link_url': '', 'badge_text': 'A few words, such as Eid offer'}
        widgets = {'products': forms.CheckboxSelectMultiple}


class NewsForm(PanelForm):
    MAIN = ('title', 'summary', 'body', 'image')

    class Meta:
        model = NewsPost
        fields = ['title', 'summary', 'body', 'image', 'kind', 'video_url', 'published_at', 'is_published']
        labels = {'body': 'Full text', 'published_at': 'Publish at', 'is_published': 'Visible to everyone'}


class CaseForm(WithType):
    MAIN = ('title', 'category', 'new_type', 'primary_image', 'video_url', 'case_summary')

    class Meta:
        model = SurgeryCase
        fields = ['title', 'category', 'primary_image', 'video_url', 'case_summary', 'procedure_details',
                  'recovery_outcome', 'outcome', 'before_image', 'after_image', 'pet_name', 'pet_species',
                  'pet_breed', 'chief_surgeon', 'treatment_date', 'is_featured', 'is_published']
        labels = {'case_summary': 'What the problem was', 'procedure_details': 'What was done',
                  'recovery_outcome': 'Recovery', 'outcome': 'Result in a few words', 'primary_image': 'Main photo',
                  'before_image': 'Photo before', 'after_image': 'Photo after', 'video_url': 'YouTube video',
                  'treatment_date': 'Date', 'is_featured': 'Show on the home page', 'is_published': 'Visible to everyone'}

    def clean(self):
        data = super().clean()
        if not any(data.get(k) for k in ('primary_image', 'before_image', 'after_image', 'video_url')):
            self.add_error('primary_image', 'Add a photo or a YouTube video.')
        return data


class CaseCategoryForm(PanelForm):
    class Meta:
        model = SurgeryCategory
        fields = ['name', 'description']


class ServiceForm(PanelForm):
    MAIN = ('name', 'name_bn', 'kind', 'fee', 'minutes', 'is_active')

    class Meta:
        model = Service
        fields = ['name', 'name_bn', 'kind', 'fee', 'minutes', 'is_active', 'note', 'sort_order']
        labels = {'name_bn': 'Name in Bangla', 'kind': 'Booked as', 'minutes': 'How many minutes',
                  'fee': 'Fee (৳)', 'note': 'Instruction for the owner', 'is_active': 'People can book it',
                  'sort_order': 'Order in the list'}
        help_texts = {'minutes': 'Empty: a visit uses the minutes of that day, a surgery 120',
                      'fee': 'Empty: a visit uses the normal fee, a surgery shows that you will tell the price'}


class NewServiceForm(PanelForm):
    """The few things a new service needs. The rest is on its own page."""
    class Meta:
        model = Service
        fields = ['name', 'name_bn', 'kind', 'fee', 'minutes']
        error_messages = {'name': {'unique': 'This service already exists.'}}


class ServiceRow(PanelForm):
    class Meta:
        model = Service
        fields = ['fee', 'minutes', 'is_active']


class FeeForm(PanelForm):
    class Meta:
        model = ClinicInfo
        fields = ['consultation_fee']


class ReviewForm(PanelForm):
    class Meta:
        model = Review
        fields = ['status', 'reply']
        labels = {'reply': 'Your reply (everyone can read it)'}


class BookingForm(PanelForm):
    MAIN = ('booking_days_ahead',)

    def main_fields(self):
        return [self['booking_days_ahead']]

    def more_fields(self):  # the two switches stand above their own days
        return [box for box in super().more_fields() if not box.name.endswith('booking_open')]

    class Meta:
        model = ClinicInfo
        fields = ['booking_open', 'surgery_booking_open', 'booking_days_ahead', 'contact_required',
                  'booking_note', 'reminders_on', 'show_results']
        labels = {'booking_open': 'People can book visits', 'surgery_booking_open': 'People can book surgeries',
                  'contact_required': 'A phone number or email is required', 'booking_days_ahead': 'How many days ahead people can book',
                  'booking_note': 'Message on the booking page',
                  'show_results': 'Show the monthly results to everyone',
                  'reminders_on': 'Remind owners about bookings, vaccines and next visits'}
        help_texts = {'contact_required': '', 'reminders_on': ''}


class PaymentMethodForm(PanelForm):
    MAIN = ('code', 'name', 'account_number', 'account_type', 'is_active')

    class Meta:
        model = PaymentMethod
        fields = ['code', 'name', 'account_number', 'account_type', 'is_active', 'instructions', 'sort_order']


class DayForm(PanelForm):
    class Meta:
        model = DoctorSchedule
        fields = ['is_available', 'start_time', 'end_time']

    def clean(self):
        data = super().clean()
        if data.get('is_available') and data.get('start_time') and data.get('end_time') and data['end_time'] <= data['start_time']:
            self.add_error('end_time', 'Closing time must be after opening time.')
        return data


class RulesForm(forms.Form):
    """For all days of one kind at once."""
    slot_duration_minutes = forms.IntegerField(min_value=5, max_value=720, widget=forms.NumberInput(attrs={'class': INPUT}))
    max_patients_per_slot = forms.IntegerField(min_value=1, max_value=50, widget=forms.NumberInput(attrs={'class': INPUT}))


class EntryForm(PanelForm):
    """One line of the accounts."""
    def __init__(self, *args, staff=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.staff = staff
        self.old_receipt = self.instance.receipt.name

    def clean_day(self):
        if self.cleaned_data['day'] > timezone.localdate():
            raise forms.ValidationError('The day cannot be in the future.')
        return self.cleaned_data['day']

    def clean_receipt(self):
        receipt = self.cleaned_data.get('receipt')
        if 'receipt' not in self.changed_data or not receipt:
            return receipt
        try:
            return check_upload(receipt, allow_pdf=True)
        except PricingError as error:
            raise forms.ValidationError(str(error))

    def save(self, commit=True):
        if self.staff:
            self.instance.staff = self.staff
        entry = super().save(commit)
        if self.old_receipt and self.old_receipt != entry.receipt.name:
            entry.receipt.storage.delete(self.old_receipt)
        return entry

    class Meta:
        model = Entry
        fields = ['category', 'amount', 'day', 'note', 'receipt']
        widgets = {'receipt': forms.FileInput}


class ClosedDateForm(PanelForm):
    class Meta:
        model = ClosedDate
        fields = ['date', 'reason']


class CustomerForm(PanelForm):
    class Meta:
        model = CustomUser
        fields = ['first_name', 'last_name', 'phone', 'is_active']
        labels = {'first_name': 'First name', 'last_name': 'Last name', 'phone': 'Phone', 'is_active': 'Can log in'}
        help_texts = {'is_active': ''}


class ClinicForm(PanelForm):
    MAIN = ('doctor_photo', 'cell_number', 'emergency_contact', 'clinic_physical_address', 'operating_hours',
            'delivery_fee')

    class Meta:
        model = ClinicInfo
        fields = ['doctor_photo', 'cell_number', 'emergency_contact', 'clinic_physical_address', 'operating_hours',
                  'delivery_fee', 'clinic_name', 'tagline', 'doctor_name', 'doctor_degrees',
                  'doctor_designation', 'doctor_institution', 'chamber_address', 'email', 'facebook_url']
        labels = {'facebook_url': 'Facebook page link', 'doctor_photo': "Doctor's photo"}
        help_texts = {'doctor_photo': 'Shown on the first page of the website and the app'}
