"""Endpoints behind the admin section of the app. Every one requires the clinic's admin email."""
from datetime import timedelta

from django.db.models import Count, ProtectedError, Q
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from rest_framework import mixins, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.response import Response

from accounts.admin_access import IsClinicAdmin
from appointments.models import Appointment, ClosedDate, DoctorSchedule
from appointments.services import local_now
from core.models import ClinicInfo, NoticeOffer
from gallery.models import SurgeryCase
from news.models import NewsPost
from shop.models import Category, Order, PaymentMethod, Product
from shop.pricing import PricingError
from shop import payments
from shop.payments import set_payment
from shop.services import set_order_status

from . import serializers as s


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
            return Response({'message': 'This is still used by products. Move or delete them first.'}, status=400)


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

    @action(detail=True, methods=['get'], url_path='file/(?P<kind>prescription|proof)')
    def file(self, request, pk=None, kind=None):
        order = get_object_or_404(Order, pk=pk)
        stored = order.prescription_file if kind == 'prescription' else order.payment_proof
        if not stored:
            return Response({'message': 'No file was attached.'}, status=404)
        return FileResponse(stored.open('rb'), filename=stored.name.rsplit('/', 1)[-1])


class AppointmentViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [IsClinicAdmin]
    serializer_class = s.AppointmentSerializer

    def get_queryset(self):
        visits = Appointment.objects.all()
        scope = self.request.query_params.get('scope')
        today = local_now().date()
        if scope == 'today':
            return visits.filter(appointment_date=today).order_by('appointment_time')
        if scope == 'upcoming':
            return visits.filter(appointment_date__gte=today, status__in=Appointment.ACTIVE_STATUSES).order_by(
                'appointment_date', 'appointment_time')
        if scope == 'payment':
            return visits.filter(payment_status='SUBMITTED').exclude(status='CANCELLED')
        return visits[:200] if self.action == 'list' else visits

    @action(detail=True, methods=['post'])
    def manage(self, request, pk=None):
        visit = get_object_or_404(Appointment, pk=pk)
        if request.data.get('status'):
            if request.data['status'] not in dict(Appointment.STATUS_CHOICES):
                raise PricingError('Unknown visit status.')
            visit.status = request.data['status']
        if request.data.get('payment_status'):
            set_payment(visit, request.data['payment_status'], request.user)
        for key in ('doctor_advice', 'prescribed_medicines', 'cancel_reason'):
            if key in request.data:
                setattr(visit, key, str(request.data[key])[:255 if key == 'cancel_reason' else 5000])
        visit.save()
        return Response(s.AppointmentSerializer(visit).data)


@api_view(['GET', 'PATCH'])
@permission_classes([IsClinicAdmin])
def clinic(request):
    info = ClinicInfo.current()
    if request.method == 'PATCH':
        form = s.ClinicSerializer(info, data=request.data, partial=True)
        form.is_valid(raise_exception=True)
        form.save()
        return Response(form.data)
    return Response(s.ClinicSerializer(info).data)
