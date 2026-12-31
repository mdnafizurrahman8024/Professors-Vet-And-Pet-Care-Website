from django import forms
from django.db import transaction

from appointments.models import ClosedDate, DoctorSchedule, Service
from community.models import Review
from core.bilingual import Bilingual, keep_bangla
from core.models import ClinicInfo, NoticeOffer
from gallery.models import SurgeryCase, SurgeryCategory
from news.models import NewsPost
from shop.models import Category, PaymentMethod, Product
from shop.services import restock

INPUT = ('w-full px-3 py-2.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 '
         'text-sm focus:outline-none focus:ring-2 focus:ring-brand-600')
CHECK = 'w-5 h-5 rounded border-slate-300 text-brand-600 focus:ring-brand-600'


class PanelForm(forms.ModelForm):
    """Gives every field the panel's look, proper date and time pickers, and a Bangla box under each text that has one."""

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


class ProductForm(PanelForm):
    # The stock when this page was opened, so a sale made meanwhile is not lost.
    stock_seen = forms.IntegerField(widget=forms.HiddenInput, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['stock_seen'].initial = self.instance.stock_quantity if self.instance.pk else None

    @transaction.atomic
    def save(self, commit=True):
        seen = self.cleaned_data.get('stock_seen')
        if self.instance.pk and seen is not None:
            self.instance.stock_quantity = restock(self.instance.pk, seen, self.cleaned_data['stock_quantity'])
        return super().save(commit)

    class Meta:
        model = Product
        fields = ['name', 'category', 'target_pet', 'image', 'short_description', 'description', 'price',
                  'discount_price', 'stock_quantity', 'manufacturer', 'expiry_date', 'video_url',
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
    class Meta:
        model = NoticeOffer
        fields = ['title', 'content', 'badge_type', 'badge_text', 'image', 'start_date', 'end_date',
                  'discount_percentage', 'discount_amount', 'offer_price', 'products', 'category',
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
    class Meta:
        model = NewsPost
        fields = ['title', 'kind', 'summary', 'body', 'image', 'video_url', 'published_at', 'is_published']
        labels = {'body': 'Full text', 'published_at': 'Publish at', 'is_published': 'Visible to everyone'}


class CaseForm(PanelForm):
    class Meta:
        model = SurgeryCase
        fields = ['title', 'category', 'pet_name', 'pet_species', 'pet_breed', 'chief_surgeon', 'case_summary',
                  'procedure_details', 'recovery_outcome', 'outcome', 'primary_image', 'before_image',
                  'after_image', 'video_url', 'treatment_date', 'is_featured', 'is_published']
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
    class Meta:
        model = Service
        fields = ['name', 'name_bn', 'kind', 'minutes', 'fee', 'note', 'is_active', 'sort_order']
        labels = {'name_bn': 'Name in Bangla', 'kind': 'Booked as', 'minutes': 'How many minutes',
                  'fee': 'Fee (৳)', 'note': 'Instruction for the owner', 'is_active': 'People can book it',
                  'sort_order': 'Order in the list'}
        help_texts = {'minutes': 'Empty: a visit uses the minutes of that day, a surgery 120',
                      'fee': 'Empty: a visit uses the normal fee, a surgery shows that you will tell the price'}


class ReviewForm(PanelForm):
    class Meta:
        model = Review
        fields = ['status', 'reply']
        labels = {'reply': 'Your reply (everyone can read it)'}


class BookingForm(PanelForm):
    class Meta:
        model = ClinicInfo
        fields = ['booking_open', 'surgery_booking_open', 'contact_required', 'booking_days_ahead',
                  'consultation_fee', 'booking_note', 'reminders_on', 'show_results']
        labels = {'booking_open': 'People can book visits', 'surgery_booking_open': 'People can book surgeries',
                  'contact_required': 'A phone number or email is required', 'booking_days_ahead': 'How many days ahead people can book',
                  'consultation_fee': 'Normal visit fee (৳)', 'booking_note': 'Message on the booking page',
                  'show_results': 'Show the monthly results to everyone',
                  'reminders_on': 'Remind owners about bookings, vaccines and next visits'}
        help_texts = {'contact_required': '', 'reminders_on': ''}


class PaymentMethodForm(PanelForm):
    class Meta:
        model = PaymentMethod
        fields = ['code', 'name', 'account_number', 'account_type', 'instructions', 'is_active', 'sort_order']


class ScheduleForm(PanelForm):
    class Meta:
        model = DoctorSchedule
        fields = ['is_available', 'start_time', 'end_time', 'slot_duration_minutes', 'max_patients_per_slot']
        labels = {'is_available': 'Open on this day', 'slot_duration_minutes': 'Offer a time every (minutes)',
                  'max_patients_per_slot': 'Patients at the same time'}

    def clean(self):
        data = super().clean()
        if data.get('start_time') and data.get('end_time') and data['end_time'] <= data['start_time']:
            self.add_error('end_time', 'Closing time must be after opening time.')
        if (data.get('slot_duration_minutes') or 0) < 5:
            self.add_error('slot_duration_minutes', 'Use at least 5 minutes.')
        return data


class ClosedDateForm(PanelForm):
    class Meta:
        model = ClosedDate
        fields = ['date', 'reason']


class ClinicForm(PanelForm):
    class Meta:
        model = ClinicInfo
        fields = ['doctor_photo', 'clinic_name', 'tagline', 'doctor_name', 'doctor_degrees', 'doctor_designation',
                  'doctor_institution', 'cell_number', 'emergency_contact', 'email', 'clinic_physical_address',
                  'chamber_address', 'operating_hours', 'delivery_fee', 'consultation_fee',
                  'facebook_url']
        labels = {'facebook_url': 'Facebook page link', 'doctor_photo': "Doctor's photo"}
        help_texts = {'doctor_photo': 'Shown on the first page of the website and the app'}
