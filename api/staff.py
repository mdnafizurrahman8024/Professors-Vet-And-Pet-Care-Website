"""Endpoints behind the admin section of the app. Every one requires the clinic's admin email."""
from datetime import timedelta

from django.db.models import Count, ProtectedError, Q
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from rest_framework import mixins, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.response import Response

from accounts.admin_access import IsClinicAdmin
from appointments import services as booking
from appointments.models import Appointment, ClosedDate, DoctorSchedule, Service, Vaccine
from appointments.reminders import add_vaccine, due_soon
from appointments.services import local_now
from community.models import Review
from core.models import ClinicInfo, NoticeOffer
from inbox.models import Message
from gallery.models import SurgeryCase, SurgeryCategory
from news.models import NewsPost
from results.numbers import results as clinic_results
from shop.models import Category, Order, PaymentMethod, Product
from shop import payments
from shop.payments import set_payment
from shop.services import counter_sale, set_order_status

from . import serializers as s
from .public import _day, _items


def dashboard_numbers():
    today = local_now().date()
    money = payments.totals()
    return {
        'visits_today': Appointment.objects.filter(
            appointment_date=today, status__in=Appointment.ACTIVE_STATUSES).count(),
        'visits_pending': Appointment.objects.filter(status='PENDING', appointment_date__gte=today).count(),
        'orders_pending': Order.objects.filter(status='PENDING').count(),
        'payments_to_check': money['to_check_count'],
        'refund_due': money['refund_due_count'],
        'surgeries_upcoming': Appointment.objects.filter(
            kind='SURGERY', appointment_date__gte=today, status__in=Appointment.ACTIVE_STATUSES).count(),
        'unread': Message.objects.unread_by_clinic().count(),
        'reviews_pending': Review.objects.filter(status='PENDING').count(),
        'out_of_stock': Product.objects.filter(is_active=True, stock_quantity=0).count(),
        'low_stock': Product.objects.filter(is_active=True, stock_quantity__lte=5).count(),
        'offers_live': NoticeOffer.objects.live().filter(
            Q(discount_percentage__gt=0) | Q(discount_amount__gt=0) | Q(offer_price__gt=0)).count(),
        'paid_this_month': money['month'],
        'orders_this_week': Order.objects.filter(
            created_at__date__gt=today - timedelta(days=7)).aggregate(n=Count('id'))['n'],
    }


@api_view(['GET'])
@permission_classes([IsClinicAdmin])
def summary(request):
    return Response(dashboard_numbers())


class StaffViewSet(viewsets.ModelViewSet):
    permission_classes = [IsClinicAdmin]

    def destroy(self, request, *args, **kwargs):
        try:
            return super().destroy(request, *args, **kwargs)
        except ProtectedError:
            return Response({'message': 'This is still in use. Move or delete what uses it first.'}, status=400)


class ProductViewSet(StaffViewSet):
    queryset = Product.objects.select_related('category').order_by('-updated_at')
    serializer_class = s.ProductSerializer


class CategoryViewSet(StaffViewSet):
    queryset = Category.objects.all()
    serializer_class = s.CategorySerializer


class OfferViewSet(StaffViewSet):
    queryset = NoticeOffer.objects.prefetch_related('products')
    serializer_class = s.OfferSerializer


class NewsViewSet(StaffViewSet):
    queryset = NewsPost.objects.all()
    serializer_class = s.NewsSerializer


class CaseViewSet(StaffViewSet):
    queryset = SurgeryCase.objects.select_related('category')
    serializer_class = s.CaseSerializer


class CaseCategoryViewSet(StaffViewSet):
    queryset = SurgeryCategory.objects.all()
    serializer_class = s.CaseCategorySerializer


class ServiceViewSet(StaffViewSet):
    queryset = Service.objects.all()
    serializer_class = s.ServiceSerializer


class ReviewViewSet(mixins.ListModelMixin, mixins.UpdateModelMixin, mixins.DestroyModelMixin,
                    viewsets.GenericViewSet):
    permission_classes = [IsClinicAdmin]
    serializer_class = s.StaffReviewSerializer

    def get_queryset(self):
        reviews = Review.objects.for_reader(None)
        status = self.request.query_params.get('status')
        return reviews.filter(status=status) if status else reviews


class PaymentMethodViewSet(StaffViewSet):
    queryset = PaymentMethod.objects.all()
    serializer_class = s.PaymentMethodSerializer


class ClosedDateViewSet(StaffViewSet):
    queryset = ClosedDate.objects.all()
    serializer_class = s.ClosedDateSerializer


class ScheduleViewSet(mixins.ListModelMixin, mixins.UpdateModelMixin, viewsets.GenericViewSet):
    permission_classes = [IsClinicAdmin]
    queryset = DoctorSchedule.objects.all()
    serializer_class = s.ScheduleSerializer


@api_view(['GET'])
@permission_classes([IsClinicAdmin])
def payment_list(request):
    tab = request.query_params.get('status') or 'check'
    return Response({'totals': payments.totals(),
                     'results': payments.listing(tab, request.query_params.get('q', ''))})


@api_view(['POST'])
@permission_classes([IsClinicAdmin])
def payment_decide(request, kind, pk):
    item = payments.decide(kind, pk, str(request.data.get('action', '')), request.user,
                           str(request.data.get('note', '')))
    return Response({'payment_status': item.payment_status, 'status': item.status})


class OrderViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [IsClinicAdmin]
    serializer_class = s.StaffOrderSerializer

    def get_queryset(self):
        orders = Order.objects.prefetch_related('items')
        status = self.request.query_params.get('status')
        if status == 'PAYMENT':
            return orders.filter(payment_status='SUBMITTED').exclude(status='CANCELLED')
        return orders.filter(status=status) if status else orders[:200] if self.action == 'list' else orders

    @action(detail=True, methods=['post'])
    def manage(self, request, pk=None):
        order = get_object_or_404(Order, pk=pk)
        if request.data.get('status'):
            order = set_order_status(order, request.data['status'])
        if request.data.get('payment_status'):
            set_payment(order, request.data['payment_status'], request.user)
        if 'staff_note' in request.data:
            order.staff_note = str(request.data['staff_note'])[:255]
        order.save(update_fields=['payment_status', 'staff_note', 'updated_at'])
        return Response(s.StaffOrderSerializer(order).data)

    @action(detail=False, methods=['post'])
    def counter(self, request):
        """A sale at the clinic desk."""
        data = request.data
        order = counter_sale(items=_items(data.get('items')), staff=request.user, discount=data.get('discount') or 0,
                             customer=str(data.get('full_name') or ''), phone=str(data.get('phone') or ''))
        return Response(s.StaffOrderSerializer(order).data, status=201)

    @action(detail=True, methods=['get'], url_path='file/(?P<kind>prescription|proof)')
    def file(self, request, pk=None, kind=None):
        order = get_object_or_404(Order, pk=pk)
        stored = order.prescription_file if kind == 'prescription' else order.payment_proof
        if not stored:
            return Response({'message': 'No file was attached.'}, status=404)
        return FileResponse(stored.open('rb'), filename=stored.name.rsplit('/', 1)[-1])


class AppointmentViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [IsClinicAdmin]
    serializer_class = s.StaffAppointmentSerializer

    def get_queryset(self):
        visits = Appointment.objects.prefetch_related('vaccines')
        scope = self.request.query_params.get('scope')
        today = local_now().date()
        if scope == 'today':
            return visits.filter(appointment_date=today).order_by('appointment_time')
        if scope == 'upcoming':
            return visits.filter(appointment_date__gte=today, status__in=Appointment.ACTIVE_STATUSES).order_by(
                'appointment_date', 'appointment_time')
        if scope == 'surgery':
            return visits.filter(kind='SURGERY', appointment_date__gte=today,
                                 status__in=Appointment.ACTIVE_STATUSES).order_by('appointment_date', 'appointment_time')
        if scope == 'payment':
            return visits.filter(payment_status='SUBMITTED').exclude(status='CANCELLED')
        if scope == 'request':
            return visits.filter(status='PENDING', appointment_date__gte=today).order_by('created_at')
        return visits[:200] if self.action == 'list' else visits

    def create(self, request):
        """Add a patient who came to the clinic."""
        visit = booking.staff_save(request.data, request.user)
        return Response({**s.StaffAppointmentSerializer(visit).data, 'warning': booking.overlap_warning(visit)}, status=201)

    @action(detail=True, methods=['post'])
    def answer(self, request, pk=None):
        """Accept a request, offer another time, or refuse it."""
        data = request.data
        visit = booking.answer_request(pk, str(data.get('action', '')), day=_day(data['date']) if data.get('date') else None,
                                       time_text=data.get('time', ''), note=data.get('note', ''))
        return Response({**s.StaffAppointmentSerializer(visit).data, 'warning': booking.offer_warning(visit)})

    @action(detail=True, methods=['post'])
    def manage(self, request, pk=None):
        visit = booking.staff_save(request.data, request.user, get_object_or_404(Appointment, pk=pk))
        return Response({**s.StaffAppointmentSerializer(visit).data, 'warning': booking.overlap_warning(visit)})


    @action(detail=True, methods=['post'])
    def vaccines(self, request, pk=None):
        visit = get_object_or_404(Appointment, pk=pk)
        add_vaccine(request.data, visit=visit)
        return Response(s.StaffAppointmentSerializer(visit).data, status=201)


@api_view(['DELETE'])
@permission_classes([IsClinicAdmin])
def vaccine(request, pk):
    get_object_or_404(Vaccine, pk=pk, by_clinic=True).delete()
    return Response(status=204)


@api_view(['GET'])
@permission_classes([IsClinicAdmin])
def due(request):
    """Vaccines and next visits of the coming two weeks."""
    return Response({'common': Vaccine.COMMON, 'results': due_soon()})


@api_view(['GET'])
@permission_classes([IsClinicAdmin])
def results(request):
    return Response(clinic_results(str(request.query_params.get('month', '')), private=True))


@api_view(['GET'])
@permission_classes([IsClinicAdmin])
def diagnoses(request):
    return Response(booking.diagnosis_choices())


@api_view(['GET', 'PATCH'])
@permission_classes([IsClinicAdmin])
def clinic(request):
    info = ClinicInfo.current()
    if request.method == 'PATCH':
        form = s.ClinicSerializer(info, data=request.data, partial=True, context={'request': request})
        form.is_valid(raise_exception=True)
        form.save()
        return Response(form.data)
    return Response(s.ClinicSerializer(info, context={'request': request}).data)
