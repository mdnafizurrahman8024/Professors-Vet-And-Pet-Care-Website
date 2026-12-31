from rest_framework.response import Response
from rest_framework.views import exception_handler

from appointments.services import BookingError
from shop.pricing import PricingError


def _first_message(data):
    if isinstance(data, dict):
        for key, value in data.items():
            text = _first_message(value)
            if text:
                return text if key in ('detail', 'non_field_errors', '__all__') else f"{key.replace('_', ' ').capitalize()}: {text}"
        return ''
    if isinstance(data, (list, tuple)):
        return _first_message(data[0]) if data else ''
    return str(data)


def handler(exc, context):
    """Every error reaches the app as {"message": "...", "errors": {...}}."""
    if isinstance(exc, (PricingError, BookingError)):
        return Response({'message': str(exc)}, status=400)
    response = exception_handler(exc, context)
    if response is not None:
        response.data = {'message': _first_message(response.data), 'errors': response.data}
    return response
