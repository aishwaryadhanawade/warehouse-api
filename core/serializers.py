import re

from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers

from .models import Location, Pallet, Shuttle, StockEvent, User

MAX_QUANTITY = 10_000
IDENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-]*$")


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "username", "role", "is_active", "date_joined"]
        read_only_fields = fields


class PalletSerializer(serializers.ModelSerializer):
    location = serializers.CharField(source="location.code", read_only=True)
    loaded_by = serializers.CharField(source="loaded_by.username", read_only=True, default=None)
    unloaded_by = serializers.CharField(source="unloaded_by.username", read_only=True, default=None)

    class Meta:
        model = Pallet
        fields = [
            "id", "pallet_number", "barcode", "item_name", "quantity", "location",
            "status", "loaded_by", "loaded_at", "unloaded_by", "unloaded_at",
        ]
        read_only_fields = fields


class LocationSerializer(serializers.ModelSerializer):
    state = serializers.SerializerMethodField()
    pallet = serializers.SerializerMethodField()

    class Meta:
        model = Location
        fields = ["code", "column", "row", "is_transfer_point", "state", "pallet"]

    def _active(self, obj):
        pallets = getattr(obj, "active_pallets", None)
        if pallets is None:
            pallets = list(obj.pallets.filter(status=Pallet.IN_STOCK).select_related("loaded_by", "location"))
        return pallets[0] if pallets else None

    def get_state(self, obj):
        if obj.is_transfer_point:
            return "transfer"
        return "occupied" if self._active(obj) else "free"

    def get_pallet(self, obj):
        pallet = self._active(obj)
        return PalletSerializer(pallet).data if pallet else None


class LoadSerializer(serializers.Serializer):
    pallet_number = serializers.CharField(max_length=50, trim_whitespace=True)
    barcode = serializers.CharField(max_length=64, trim_whitespace=True)
    item_name = serializers.CharField(max_length=120, trim_whitespace=True)
    quantity = serializers.IntegerField(min_value=1, max_value=MAX_QUANTITY)
    location = serializers.CharField(max_length=2, trim_whitespace=True)

    def validate_pallet_number(self, value):
        if not IDENT_RE.match(value):
            raise serializers.ValidationError("Use letters, digits, '.', '_' or '-' only.")
        return value

    def validate_barcode(self, value):
        if not IDENT_RE.match(value):
            raise serializers.ValidationError("Use letters, digits, '.', '_' or '-' only.")
        return value

    def validate_location(self, value):
        code = value.upper()
        try:
            location = Location.objects.get(code=code)
        except Location.DoesNotExist:
            raise serializers.ValidationError(f"Location {code} does not exist (valid: A1-E5).")
        if location.is_transfer_point:
            raise serializers.ValidationError("A1 is the transfer point and cannot store a pallet.")
        return code


class StockEventSerializer(serializers.ModelSerializer):
    pallet_number = serializers.CharField(source="pallet.pallet_number")
    location = serializers.CharField(source="location.code")
    user = serializers.CharField(source="user.username", default=None)

    class Meta:
        model = StockEvent
        fields = ["id", "event_type", "pallet_number", "location", "user", "created_at"]


class ShuttleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Shuttle
        fields = ["identifier", "status", "battery_percent"]


class UserCreateSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150, trim_whitespace=True)
    password = serializers.CharField(write_only=True, max_length=128, trim_whitespace=False)
    # Admins can only create auditors and technicians through the API.
    role = serializers.ChoiceField(choices=[User.AUDITOR, User.TECHNICIAN])

    def validate_username(self, value):
        if not re.match(r"^[\w.@+-]+$", value):
            raise serializers.ValidationError("Letters, digits and @/./+/-/_ only.")
        if User.objects.filter(username__iexact=value).exists():
            raise serializers.ValidationError("A user with this username already exists.")
        return value

    def validate(self, attrs):
        validate_password(attrs["password"], user=User(username=attrs["username"]))
        return attrs

    def create(self, validated_data):
        return User.objects.create_user(**validated_data)


class UserUpdateSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=[User.AUDITOR, User.TECHNICIAN], required=False)
    is_active = serializers.BooleanField(required=False)


class PasswordResetSerializer(serializers.Serializer):
    password = serializers.CharField(write_only=True, max_length=128, trim_whitespace=False)

    def validate_password(self, value):
        validate_password(value, user=self.context.get("target_user"))
        return value
