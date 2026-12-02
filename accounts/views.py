from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from rest_framework import generics, permissions, status, viewsets
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken

from store import otp as otp_service

from .models import Address
from .serializers import (
    AddressSerializer,
    ChangePasswordSerializer,
    LoginSerializer,
    PasswordResetSerializer,
    RegisterSerializer,
    UserSerializer,
)


def auth_payload(user):
    refresh = RefreshToken.for_user(user)
    return {"user": UserSerializer(user).data, "access": str(refresh.access_token), "refresh": str(refresh)}


class RegisterView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_scope = "auth"

    def post(self, request):
        ser = RegisterSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        code = (ser.validated_data.get("code") or "").strip()
        with transaction.atomic():
            if settings.REGISTER_REQUIRES_OTP:
                if not code:
                    raise ValidationError({"detail": "মোবাইল নম্বরে পাঠানো ৬ ডিজিটের কোড দিন।", "code": "otp_required"})
                otp_service.consume_code(ser.validated_data["phone"], code, "register")
            user = ser.save()
        return Response(auth_payload(user), status=status.HTTP_201_CREATED)


class PasswordResetView(APIView):
    """POST {phone, code, new_password} — OTP সঠিক হলে নতুন পাসওয়ার্ড বসায় (আগে /api/otp/send/ এ purpose=reset)।"""

    permission_classes = [permissions.AllowAny]
    throttle_scope = "auth"

    def post(self, request):
        ser = PasswordResetSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        phone, code = ser.validated_data["phone"], ser.validated_data["code"].strip()
        user = get_user_model().objects.filter(phone=phone, is_active=True, is_staff=False).first()
        with transaction.atomic():
            otp_service.consume_code(phone, code, "reset")
            if not user:
                raise ValidationError({"detail": "কোডটি সঠিক নয়।", "code": "otp_invalid"})
            user.set_password(ser.validated_data["new_password"])
            user.save(update_fields=["password"])
        return Response({"detail": "পাসওয়ার্ড পরিবর্তন হয়েছে। এখন নতুন পাসওয়ার্ড দিয়ে লগইন করুন।"})


class LoginView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_scope = "auth"

    def post(self, request):
        ser = LoginSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        return Response(auth_payload(ser.validated_data["user"]))


class MeView(generics.RetrieveUpdateAPIView):
    serializer_class = UserSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_object(self):
        return self.request.user

    def perform_update(self, serializer):
        email = serializer.validated_data.get("email")
        if email and type(self.request.user).objects.filter(email__iexact=email).exclude(pk=self.request.user.pk).exists():
            from rest_framework import serializers as s

            raise s.ValidationError({"email": "এই ইমেইল অন্য অ্যাকাউন্টে ব্যবহার হচ্ছে।"})
        serializer.save()


class ChangePasswordView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        ser = ChangePasswordSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        if not request.user.check_password(ser.validated_data["old_password"]):
            return Response({"old_password": ["বর্তমান পাসওয়ার্ড ভুল।"]}, status=400)
        request.user.set_password(ser.validated_data["new_password"])
        request.user.save(update_fields=["password"])
        return Response({"detail": "পাসওয়ার্ড পরিবর্তন হয়েছে।"})


class AddressViewSet(viewsets.ModelViewSet):
    serializer_class = AddressSerializer
    permission_classes = [permissions.IsAuthenticated]
    pagination_class = None

    def get_queryset(self):
        return Address.objects.filter(user=self.request.user)

    def perform_create(self, serializer):
        first = not Address.objects.filter(user=self.request.user).exists()
        serializer.save(user=self.request.user, is_default=serializer.validated_data.get("is_default", False) or first)
