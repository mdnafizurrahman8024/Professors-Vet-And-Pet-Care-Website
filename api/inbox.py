"""Messages and updates, for customers and for the clinic."""
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from accounts.admin_access import IsClinicAdmin, is_clinic_admin
from accounts.models import CustomUser
from core.bangla import to_bangla
from inbox import services
from inbox.models import Message
from inbox.views import photo_file

from .public import many, throttle


class MessageSerializer(serializers.ModelSerializer):
    booking_id = serializers.CharField(source='visit.booking_id', default='', read_only=True)
    order_number = serializers.CharField(source='order.order_number', default='', read_only=True)
    has_offer = serializers.SerializerMethodField()
    has_photo = serializers.SerializerMethodField()
    text_bn = serializers.SerializerMethodField()

    class Meta:
        model = Message
        fields = ['id', 'topic', 'text', 'text_bn', 'to_clinic', 'automatic', 'created_at', 'read_at',
                  'visit', 'booking_id', 'order', 'order_number', 'user', 'has_offer', 'has_photo']

    def get_has_photo(self, obj):
        return bool(obj.photo)

    def get_text_bn(self, obj):
        return obj.text_bn or (to_bangla(obj.text) if obj.automatic else '')

    def get_has_offer(self, obj):
        return bool(obj.visit and obj.visit.offer)


def person(user, request):
    return {'id': user.pk, 'name': str(user), 'phone': user.phone or '', 'email': user.email or '',
            'avatar': request.build_absolute_uri(user.avatar.url) if user.avatar else None}


@api_view(['GET'])
@throttle('inbox')
def count(request):
    """Asked every minute by an open app, so it stays small."""
    data = {'unread': Message.objects.unread_by(request.user).count()}
    if is_clinic_admin(request.user):
        data['clinic_unread'] = Message.objects.unread_by_clinic().count()
    return Response(data)


@api_view(['GET', 'POST'])
@throttle('inbox')
def mine(request):
    if request.method == 'POST':
        message = services.write_to_clinic(request.user, request.data.get('text'), request.FILES.get('photo'))
        return Response(MessageSerializer(message).data, status=201)
    lines = Message.objects.for_customer(request.user).select_related('visit', 'order')[:200]
    data = many(MessageSerializer, lines, request)
    services.read_by_customer(request.user)
    return Response(data)


@api_view(['GET'])
def photo(request, pk):
    return photo_file(services.photo_of(request.user, pk))


@api_view(['GET', 'POST'])
@permission_classes([IsClinicAdmin])
def clinic(request):
    """Alerts and conversations. POST marks one alert ("id") or all of them as seen."""
    if request.method == 'POST':
        pk = request.data.get('id')
        alerts = Message.objects.unread_by_clinic().filter(automatic=True)
        services.mark_read(alerts.filter(pk=pk) if pk else alerts)
    alerts = Message.objects.filter(to_clinic=True, automatic=True).select_related('visit', 'order')[:150]
    return Response({
        'alerts': many(MessageSerializer, alerts, request),
        'talks': [{'person': person(t['user'], request), 'text': t['last'].text, 'has_photo': bool(t['last'].photo), 'to_clinic': t['last'].to_clinic,
                   'at': t['last'].created_at, 'unread': t['unread']}
                  for t in services.conversations(str(request.query_params.get('q', '')))],
    })


@api_view(['GET', 'POST'])
@permission_classes([IsClinicAdmin])
def talk(request, user_id):
    """One customer's conversation, with the updates they were sent."""
    user = get_object_or_404(CustomUser, pk=user_id)
    if request.method == 'POST':
        message = services.write_to_customer(user, request.data.get('text'), request.user, request.FILES.get('photo'))
        return Response(MessageSerializer(message).data, status=201)
    lines = Message.objects.for_customer(user).select_related('visit', 'order')[:200]
    data = {'person': person(user, request), 'lines': many(MessageSerializer, lines, request)}
    services.read_by_clinic(user)
    return Response(data)
