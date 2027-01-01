from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from rest_framework import serializers

from accounts.models import Pet
from appointments.care import file_url
from appointments.models import (
    Appointment, ClosedDate, DoctorSchedule, PrescriptionPhoto, RecoveryUpdate, Service, Vaccine)
from appointments.prescription import prescription_url
from community.models import Review
from core.bilingual import keep_bangla
from core.models import ClinicInfo, NoticeOffer
from core.youtube import youtube_id
from gallery.models import SurgeryCase, SurgeryCategory
from news.models import NewsPost
from shop.models import Category, Order, OrderItem, PaymentMethod, Product
from shop.services import check_upload, restock
from shop.slips import slip_url


class CleanModelSerializer(serializers.ModelSerializer):
    """Runs the model's own clean() so both admin panels enforce the same rules."""

    def validate(self, attrs):
        related = {f.name for f in self.Meta.model._meta.many_to_many}
        plain = {k: v for k, v in attrs.items() if k not in related}
        obj = self.Meta.model(**{
            **({f.attname: getattr(self.instance, f.attname) for f in self.instance._meta.concrete_fields}
               if self.instance else {}), })
        for key, value in plain.items():
            setattr(obj, key, value)
        try:
            obj.clean()
        except DjangoValidationError as error:
            raise serializers.ValidationError(
                error.message_dict if hasattr(error, 'error_dict') else error.messages)
        for key in plain:  # clean() may normalise a value, such as an upper-case coupon code
            attrs[key] = getattr(obj, key)
        return attrs


class BilingualSerializer(serializers.ModelSerializer):
    """Adds 'bangla': {field: text}. Only the fields that were sent change."""
    bangla = serializers.DictField(child=serializers.CharField(allow_blank=True), required=False)

    def validate_bangla(self, given):
        return keep_bangla(self.Meta.model, given, self.instance.bangla if self.instance else None)


class CategorySerializer(BilingualSerializer, CleanModelSerializer):
    class Meta:
        model = Category
        fields = ['id', 'name', 'slug', 'description', 'image', 'bangla']


class ProductSerializer(BilingualSerializer, CleanModelSerializer):
    category_name = serializers.CharField(source='category.name', read_only=True)
    category_slug = serializers.CharField(source='category.slug', read_only=True)
    current_price = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    offer_id = serializers.SerializerMethodField()
    youtube_id = serializers.SerializerMethodField()
    # The stock the form showed when it was opened, so a sale made meanwhile is not lost.
    stock_seen = serializers.IntegerField(write_only=True, required=False, min_value=0)

    class Meta:
        model = Product
        fields = [
            'id', 'name', 'slug', 'sku', 'category', 'category_name', 'category_slug', 'target_pet',
            'short_description', 'description', 'price', 'discount_price', 'current_price', 'offer_id',
            'stock_quantity', 'is_prescription_required', 'image', 'video_url', 'youtube_id',
            'manufacturer', 'expiry_date', 'is_active', 'is_featured', 'stock_seen', 'bangla']

    def validate(self, attrs):
        seen = attrs.pop('stock_seen', None)
        attrs = super().validate(attrs)
        self.stock_seen = seen
        return attrs

    @transaction.atomic
    def update(self, instance, data):
        seen = instance.stock_quantity if self.stock_seen is None else self.stock_seen
        data['stock_quantity'] = restock(instance.pk, seen, data.get('stock_quantity', seen))
        return super().update(instance, data)

    def get_offer_id(self, obj):
        return obj.active_offer.id if obj.active_offer else None

    def get_youtube_id(self, obj):
        return youtube_id(obj.video_url)


class OfferSerializer(BilingualSerializer, CleanModelSerializer):
    schedule_state = serializers.CharField(read_only=True)
    youtube_id = serializers.SerializerMethodField()

    class Meta:
        model = NoticeOffer
        fields = [
            'id', 'title', 'content', 'badge_text', 'badge_type', 'discount_code', 'discount_percentage',
            'discount_amount', 'offer_price', 'min_order_amount', 'products', 'category', 'image',
            'video_url', 'youtube_id', 'start_date', 'end_date', 'is_active', 'is_marquee', 'is_banner',
            'priority', 'schedule_state', 'bangla']

    def get_youtube_id(self, obj):
        return youtube_id(obj.video_url)


class NewsSerializer(BilingualSerializer, CleanModelSerializer):
    youtube_id = serializers.SerializerMethodField()

    class Meta:
        model = NewsPost
        fields = ['id', 'title', 'kind', 'summary', 'body', 'image', 'video_url', 'youtube_id',
                  'is_published', 'published_at', 'bangla']

    def get_youtube_id(self, obj):
        return youtube_id(obj.video_url)


class CaseCategorySerializer(BilingualSerializer):
    class Meta:
        model = SurgeryCategory
        fields = ['id', 'name', 'slug', 'description', 'bangla']
        read_only_fields = ['slug']


class CaseSerializer(BilingualSerializer, CleanModelSerializer):
    category_name = serializers.CharField(source='category.name', read_only=True)
    category_slug = serializers.CharField(source='category.slug', read_only=True)
    youtube_id = serializers.SerializerMethodField()
    cover = serializers.SerializerMethodField()

    class Meta:
        model = SurgeryCase
        fields = [
            'id', 'title', 'category', 'category_name', 'category_slug', 'pet_name', 'pet_species', 'pet_breed',
            'chief_surgeon', 'case_summary', 'procedure_details', 'recovery_outcome', 'outcome', 'primary_image',
            'before_image', 'after_image', 'video_url', 'youtube_id', 'cover', 'treatment_date', 'is_featured',
            'is_published', 'bangla']

    def get_cover(self, obj):
        request = self.context.get('request')
        return request.build_absolute_uri(obj.cover) if request and obj.cover else obj.cover

    def get_youtube_id(self, obj):
        return youtube_id(obj.video_url)


class PaymentMethodSerializer(BilingualSerializer, CleanModelSerializer):
    needs_transaction = serializers.BooleanField(read_only=True)

    class Meta:
        model = PaymentMethod
        fields = ['id', 'code', 'name', 'account_number', 'account_type', 'instructions', 'is_active',
                  'sort_order', 'needs_transaction', 'bangla']


class ServiceSerializer(BilingualSerializer):
    class Meta:
        model = Service
        fields = ['id', 'name', 'name_bn', 'kind', 'note', 'minutes', 'fee', 'is_active', 'sort_order', 'bangla']


class ReviewSerializer(serializers.ModelSerializer):
    author = serializers.CharField(read_only=True)
    avatar = serializers.ImageField(source='user.avatar', read_only=True)
    like_count = serializers.IntegerField(read_only=True, default=0)
    liked = serializers.BooleanField(read_only=True, default=False)

    class Meta:
        model = Review
        fields = ['id', 'author', 'avatar', 'pet_name', 'pet_species', 'photo', 'problem', 'story', 'helped',
                  'treatment', 'service', 'status', 'reply', 'like_count', 'liked', 'created_at']


class StaffReviewSerializer(ReviewSerializer):
    """Staff decide what is shown and answer. They cannot rewrite what the owner said."""
    class Meta(ReviewSerializer.Meta):
        read_only_fields = [f for f in ReviewSerializer.Meta.fields if f not in ('status', 'reply')]


class ScheduleSerializer(serializers.ModelSerializer):
    day_name = serializers.CharField(source='get_day_of_week_display', read_only=True)

    class Meta:
        model = DoctorSchedule
        fields = ['id', 'kind', 'day_of_week', 'day_name', 'is_available', 'start_time', 'end_time',
                  'slot_duration_minutes', 'max_patients_per_slot']
        read_only_fields = ['kind', 'day_of_week']
        extra_kwargs = {'slot_duration_minutes': {'min_value': 5}, 'max_patients_per_slot': {'min_value': 1}}

    def validate(self, attrs):
        start = attrs.get('start_time', getattr(self.instance, 'start_time', None))
        end = attrs.get('end_time', getattr(self.instance, 'end_time', None))
        if start and end and end <= start:
            raise serializers.ValidationError('Closing time must be after opening time.')
        return attrs


class ClosedDateSerializer(BilingualSerializer):
    class Meta:
        model = ClosedDate
        fields = ['id', 'date', 'reason', 'bangla']


class ClinicSerializer(BilingualSerializer):
    def validate_doctor_photo(self, photo):
        return check_upload(photo)

    class Meta:
        model = ClinicInfo
        fields = ['clinic_name', 'tagline', 'doctor_name', 'doctor_degrees', 'doctor_designation',
                  'doctor_institution', 'cell_number', 'email', 'chamber_address', 'clinic_physical_address',
                  'map_latitude', 'map_longitude', 'operating_hours', 'emergency_contact',
                  'delivery_fee', 'consultation_fee', 'booking_open', 'surgery_booking_open',
                  'booking_days_ahead', 'contact_required', 'booking_note', 'show_results', 'facebook_url',
                  'doctor_photo', 'reminders_on', 'bangla']


class PetSerializer(serializers.ModelSerializer):
    class Meta:
        model = Pet
        fields = ['id', 'name', 'species', 'breed', 'breed_type', 'gender', 'age_years', 'age_months', 'weight_kg',
                  'medical_history', 'photo']


class VaccineSerializer(serializers.ModelSerializer):
    class Meta:
        model = Vaccine
        fields = ['id', 'pet', 'pet_name', 'name', 'given_on', 'next_due', 'by_clinic']


class PrescriptionPhotoSerializer(serializers.ModelSerializer):
    url = serializers.SerializerMethodField()

    class Meta:
        model = PrescriptionPhoto
        fields = ['id', 'url', 'is_pdf']

    def get_url(self, obj):
        return file_url(obj)


class RecoveryUpdateSerializer(serializers.ModelSerializer):
    photo_url = serializers.SerializerMethodField()
    outcome_display = serializers.CharField(source='get_outcome_display', read_only=True)

    class Meta:
        model = RecoveryUpdate
        fields = ['id', 'day', 'outcome', 'outcome_display', 'note', 'photo_url']

    def get_photo_url(self, obj):
        return file_url(obj)


class AppointmentSerializer(serializers.ModelSerializer):
    prescriptions = PrescriptionPhotoSerializer(many=True, read_only=True)
    updates = RecoveryUpdateSerializer(many=True, read_only=True)
    slip_url = serializers.SerializerMethodField()
    prescription_url = serializers.SerializerMethodField()
    vaccines = VaccineSerializer(many=True, read_only=True)
    can_change = serializers.BooleanField(read_only=True)
    appointment_time = serializers.TimeField(format='%H:%M', read_only=True)
    time_display = serializers.TimeField(source='appointment_time', format='%I:%M %p', read_only=True)

    offered_time = serializers.SerializerMethodField()
    offered_display = serializers.SerializerMethodField()
    has_offer = serializers.SerializerMethodField()

    class Meta:
        model = Appointment
        fields = [
            'id', 'booking_id', 'owner_name', 'owner_phone', 'owner_email', 'owner_address', 'pet_name',
            'pet_species', 'pet_breed', 'breed_type', 'pet_age', 'kind', 'service_type', 'duration_minutes', 'appointment_date', 'appointment_time',
            'time_display', 'symptoms', 'status', 'source', 'diagnosis', 'doctor_advice', 'prescribed_medicines', 'consultation_fee',
            'payment_method', 'payment_status', 'transaction_id', 'cancel_reason', 'can_change', 'created_at', 'slip_url',
            'has_offer', 'offered_date', 'offered_time', 'offered_display', 'offered_note', 'pet_gender', 'weight_kg',
            'temperature_c', 'vaccinated', 'tests', 'outcome', 'follow_up_date', 'prescription_url', 'vaccines',
            'prescriptions', 'updates']

    def get_slip_url(self, obj):
        return slip_url(obj)

    def get_prescription_url(self, obj):
        return prescription_url(obj)

    def get_has_offer(self, obj):
        return bool(obj.offer)

    def get_offered_time(self, obj):
        return f'{obj.offered_time:%H:%M}' if obj.offered_time else ''

    def get_offered_display(self, obj):
        return f'{obj.offered_time:%I:%M %p}' if obj.offered_time else ''


class StaffAppointmentSerializer(AppointmentSerializer):
    has_account = serializers.SerializerMethodField()

    class Meta(AppointmentSerializer.Meta):
        fields = AppointmentSerializer.Meta.fields + ['user', 'has_account', 'research_ok']

    def get_has_account(self, obj):
        return obj.user_id is not None


class OrderItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrderItem
        fields = ['product', 'product_name', 'price', 'quantity', 'total_price']


class OrderSerializer(serializers.ModelSerializer):
    slip_url = serializers.SerializerMethodField()
    items = OrderItemSerializer(many=True, read_only=True)

    class Meta:
        model = Order
        fields = [
            'id', 'order_number', 'full_name', 'email', 'phone', 'shipping_address', 'city', 'order_notes',
            'subtotal', 'discount_amount', 'coupon_code', 'delivery_fee', 'total_amount', 'payment_method',
            'payment_status', 'transaction_id', 'status', 'staff_note', 'items', 'created_at', 'slip_url']

    def get_slip_url(self, obj):
        return slip_url(obj)


class StaffOrderSerializer(OrderSerializer):
    has_prescription = serializers.SerializerMethodField()
    has_payment_proof = serializers.SerializerMethodField()

    class Meta(OrderSerializer.Meta):
        fields = OrderSerializer.Meta.fields + ['has_prescription', 'has_payment_proof', 'source']

    def get_has_prescription(self, obj):
        return bool(obj.prescription_file)

    def get_has_payment_proof(self, obj):
        return bool(obj.payment_proof)
