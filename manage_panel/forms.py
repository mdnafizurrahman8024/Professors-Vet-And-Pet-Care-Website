from django import forms

from appointments.models import ClosedDate, DoctorSchedule
from core.models import ClinicInfo, NoticeOffer
from gallery.models import SurgeryCase
from news.models import NewsPost
from shop.models import Category, PaymentMethod, Product

INPUT = ('w-full px-3 py-2.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 '
         'text-sm focus:outline-none focus:ring-2 focus:ring-brand-600')
CHECK = 'w-5 h-5 rounded border-slate-300 text-brand-600 focus:ring-brand-600'


class PanelForm(forms.ModelForm):
    """Gives every field the panel's look, and proper date and time pickers."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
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


class ProductForm(PanelForm):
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


class PaymentMethodForm(PanelForm):
    class Meta:
        model = PaymentMethod
        fields = ['code', 'name', 'account_number', 'account_type', 'instructions', 'is_active', 'sort_order']


class ScheduleForm(PanelForm):
    class Meta:
        model = DoctorSchedule
        fields = ['is_available', 'start_time', 'end_time', 'slot_duration_minutes', 'max_patients_per_slot']
        labels = {'is_available': 'Open on this day', 'slot_duration_minutes': 'Minutes per visit',
                  'max_patients_per_slot': 'Patients per time'}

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
        fields = ['clinic_name', 'tagline', 'doctor_name', 'doctor_degrees', 'doctor_designation',
                  'doctor_institution', 'cell_number', 'emergency_contact', 'email', 'clinic_physical_address',
                  'chamber_address', 'operating_hours', 'delivery_fee', 'consultation_fee']
