"""Internal prize API for eBird challenge lucky draws (see PRIZE_API.md).

Called server-to-server by singaporebirds.com. Authenticated only by
``Authorization: Bearer <PRIZE_API_TOKEN>``; no session/JWT auth, so no CSRF.
"""

import hmac
import logging

import phonenumbers
from django.conf import settings
from rest_framework import serializers, status
from rest_framework.exceptions import APIException
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.order.prizes import (
    PrizeError,
    mark_prize_dispatched,
    order_product_title,
    place_prize_order,
    prize_stock,
)

logger = logging.getLogger(__name__)


class PrizeAPIError(APIException):
    """Returns ``data`` verbatim as the response body."""

    def __init__(self, status_code, data):
        self.status_code = status_code
        self.detail = data


class PrizeAPIView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        expected = getattr(settings, "PRIZE_API_TOKEN", "") or ""
        if not expected:
            raise PrizeAPIError(
                status.HTTP_503_SERVICE_UNAVAILABLE, {"error": "not_configured"}
            )
        header = request.META.get("HTTP_AUTHORIZATION", "")
        scheme, _, token = header.partition(" ")
        token = token.strip()
        if scheme.lower() != "bearer" or not token or not hmac.compare_digest(
            token.encode(), expected.encode()
        ):
            raise PrizeAPIError(status.HTTP_401_UNAUTHORIZED, {"error": "unauthorized"})


class RecipientSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=255)
    line1 = serializers.CharField(max_length=255)
    line2 = serializers.CharField(max_length=255, allow_blank=True, required=False, default="")
    postcode = serializers.RegexField(
        r"^\d{6}$", error_messages={"invalid": "Enter a 6-digit Singapore postal code."}
    )
    phone = serializers.CharField(max_length=32, allow_blank=True, required=False, default="")
    email = serializers.EmailField(max_length=254)

    def validate_phone(self, value):
        value = (value or "").strip()
        if not value:
            return ""
        try:
            number = phonenumbers.parse(value, "SG")
        except phonenumbers.NumberParseException:
            raise serializers.ValidationError("Enter a valid phone number.")
        if not phonenumbers.is_valid_number(number):
            raise serializers.ValidationError("Enter a valid phone number.")
        return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)


class PrizeOrderRequestSerializer(serializers.Serializer):
    reference = serializers.CharField(min_length=1, max_length=64)
    product_id = serializers.IntegerField(min_value=1)
    recipient = RecipientSerializer()
    note = serializers.CharField(max_length=1000, allow_blank=True, required=False, default="")


class PrizeStockView(PrizeAPIView):
    def get(self, request):
        return Response({"items": prize_stock(request)})


class PrizeOrderCreateView(PrizeAPIView):
    def post(self, request):
        ser = PrizeOrderRequestSerializer(data=request.data)
        if not ser.is_valid():
            return Response(
                {"error": "invalid_request", "fields": ser.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )
        data = ser.validated_data
        try:
            order, created = place_prize_order(
                reference=data["reference"],
                product_id=data["product_id"],
                recipient=data["recipient"],
                note=data.get("note", ""),
            )
        except PrizeError as exc:
            code = (
                status.HTTP_409_CONFLICT
                if exc.code == "out_of_stock"
                else status.HTTP_400_BAD_REQUEST
            )
            body = {"error": exc.code}
            if exc.detail:
                body["detail"] = exc.detail
            return Response(body, status=code)

        return Response(
            {"order_number": order.number, "product_title": order_product_title(order)},
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class PrizeOrderDispatchedView(PrizeAPIView):
    def post(self, request, order_number):
        try:
            order = mark_prize_dispatched(order_number)
        except PrizeError as exc:
            return Response(
                {"error": exc.code, "detail": exc.detail},
                status=status.HTTP_409_CONFLICT,
            )
        if order is None:
            return Response({"error": "not_found"}, status=status.HTTP_404_NOT_FOUND)
        return Response({"order_number": order.number, "status": order.status})
