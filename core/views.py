from django.contrib.auth import authenticate
from django.db import connection
from datetime import timedelta

from django.conf import settings
from django.db.models import Q
from django.http import JsonResponse
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from . import services
from .exceptions import Conflict
from .models import Location, Pallet, SessionToken, Shuttle, StockEvent, User
from .permissions import IsAdminRole, IsAuditorOrAdmin, IsTechnicianOrAdmin
from .serializers import (
    LoadSerializer, LocationSerializer, PalletSerializer, PasswordResetSerializer, ShuttleSerializer,
    StockEventSerializer, UserCreateSerializer, UserSerializer, UserUpdateSerializer,
)


def health(request):
    """Unauthenticated readiness probe (also checks the database is reachable)."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except Exception:
        return JsonResponse({"status": "error"}, status=503)
    return JsonResponse({"status": "ok"})


# --- Auth -----------------------------------------------------------------
class LoginView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    def post(self, request):
        username = request.data.get("username")
        password = request.data.get("password")
        if not isinstance(username, str) or not isinstance(password, str) or not username or not password:
            raise serializers.ValidationError({"non_field_errors": ["Username and password are required."]})
        # authenticate() rejects inactive users, so removed accounts cannot log in.
        user = authenticate(request, username=username.strip(), password=password)
        if user is None:
            raise serializers.ValidationError({"non_field_errors": ["Invalid username or password."]})
        # Housekeeping: drop this user's expired sessions, then start a new one for this login.
        cutoff = timezone.now() - timedelta(hours=settings.SESSION_TOKEN_TTL_HOURS)
        SessionToken.objects.filter(user=user, created__lt=cutoff).delete()
        token = SessionToken.objects.create(user=user)
        return Response({"token": token.key, "user": UserSerializer(user).data})


class LogoutView(APIView):
    def post(self, request):
        # request.auth is the token used for this request: only this session ends.
        request.auth.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    def get(self, request):
        return Response(UserSerializer(request.user).data)


# --- Map / stock ------------------------------------------------------------
class LocationListView(APIView):
    def get(self, request):
        return Response(LocationSerializer(services.locations_with_pallets(), many=True).data)


class LocationDetailView(APIView):
    def get(self, request, code):
        location = services.locations_with_pallets().filter(code=code.upper()).first()
        if location is None:
            raise NotFound(f"Location {code} does not exist.")
        return Response(LocationSerializer(location).data)


class LoadView(APIView):
    permission_classes = [IsTechnicianOrAdmin]

    def post(self, request):
        data = LoadSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        pallet = services.load_pallet(
            user=request.user, pallet_number=v["pallet_number"], barcode=v["barcode"],
            item_name=v["item_name"], quantity=v["quantity"], location_code=v["location"],
        )
        return Response(PalletSerializer(pallet).data, status=status.HTTP_201_CREATED)


class UnloadView(APIView):
    permission_classes = [IsTechnicianOrAdmin]

    def post(self, request, code):
        pallet = services.unload_location(user=request.user, location_code=code)
        return Response(PalletSerializer(pallet).data)


class PalletListView(APIView):
    """In-stock pallets by default; ?status=removed|all and ?search= for inspection."""

    def get(self, request):
        qs = Pallet.objects.select_related("location", "loaded_by", "unloaded_by")
        state = request.query_params.get("status", Pallet.IN_STOCK)
        if state in (Pallet.IN_STOCK, Pallet.REMOVED):
            qs = qs.filter(status=state)
        elif state != "all":
            raise serializers.ValidationError({"status": ["Use in_stock, removed or all."]})
        search = request.query_params.get("search", "").strip()
        if search:
            qs = qs.filter(
                Q(pallet_number__icontains=search) | Q(barcode__icontains=search)
                | Q(item_name__icontains=search) | Q(location__code__iexact=search)
            )
        return Response(PalletSerializer(qs[:500], many=True).data)


class PalletDetailView(APIView):
    def get(self, request, pk):
        pallet = Pallet.objects.select_related("location", "loaded_by", "unloaded_by").filter(pk=pk).first()
        if pallet is None:
            raise NotFound("Pallet not found.")
        return Response(PalletSerializer(pallet).data)


class ShuttleView(APIView):
    def get(self, request):
        shuttle = Shuttle.objects.order_by("id").first()
        if shuttle is None:
            raise NotFound("No shuttle configured.")
        return Response(ShuttleSerializer(shuttle).data)


# --- Auditor dashboard ------------------------------------------------------
class DashboardSummaryView(APIView):
    permission_classes = [IsAuditorOrAdmin]

    def get(self, request):
        events = StockEvent.objects.select_related("pallet", "location", "user")[:10]
        return Response({**services.summary(), "recent_events": StockEventSerializer(events, many=True).data})


class DashboardHistoryView(APIView):
    permission_classes = [IsAuditorOrAdmin]

    def get(self, request):
        try:
            days = int(request.query_params.get("days", 7))
        except ValueError:
            days = 7
        days = max(1, min(days, 31))
        return Response(services.history(days))


# --- User administration ----------------------------------------------------
class UserListCreateView(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request):
        return Response(UserSerializer(User.objects.order_by("username"), many=True).data)

    def post(self, request):
        data = UserCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        user = data.save()
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)


def _get_user(pk):
    user = User.objects.filter(pk=pk).first()
    if user is None:
        raise NotFound("User not found.")
    return user


class UserDetailView(APIView):
    permission_classes = [IsAdminRole]

    def patch(self, request, pk):
        user = _get_user(pk)
        data = UserUpdateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        changes = data.validated_data
        if user.role == User.ADMIN and changes:
            # Keeps at least one admin alive and prevents self-lockout.
            raise Conflict("Admin accounts cannot be demoted or deactivated here.")
        if "role" in changes:
            user.role = changes["role"]
        if "is_active" in changes:
            user.is_active = changes["is_active"]
        user.save()
        if not user.is_active:
            user.session_tokens.all().delete()  # revoke every session immediately
        return Response(UserSerializer(user).data)


class UserResetPasswordView(APIView):
    permission_classes = [IsAdminRole]

    def post(self, request, pk):
        user = _get_user(pk)
        data = PasswordResetSerializer(data=request.data, context={"target_user": user})
        data.is_valid(raise_exception=True)
        user.set_password(data.validated_data["password"])
        user.save(update_fields=["password"])
        user.session_tokens.all().delete()  # force re-login on every device
        return Response(status=status.HTTP_204_NO_CONTENT)
