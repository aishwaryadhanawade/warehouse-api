import secrets

from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models import Q

# 5x5 grid, A1 is the transfer point -> 24 storage locations.
STORAGE_CAPACITY = 24


class User(AbstractUser):
    ADMIN = "admin"
    AUDITOR = "auditor"
    TECHNICIAN = "technician"
    ROLE_CHOICES = [(ADMIN, "Admin"), (AUDITOR, "Auditor"), (TECHNICIAN, "Technician")]

    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default=TECHNICIAN)

    @property
    def is_admin_role(self) -> bool:
        return self.role == self.ADMIN


def _new_token_key() -> str:
    return secrets.token_hex(20)  # 40 hex chars, 160 bits of randomness


class SessionToken(models.Model):
    """One row per login (per browser/device), so signing out of one session leaves the others alone."""

    key = models.CharField(max_length=40, primary_key=True, default=_new_token_key, editable=False)
    user = models.ForeignKey("User", on_delete=models.CASCADE, related_name="session_tokens")
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["user"])]


class Location(models.Model):
    """One cell of the 5x5 floor. A1 is the transfer point and never stores stock."""

    code = models.CharField(max_length=2, unique=True)  # e.g. "B2"
    column = models.CharField(max_length=1)  # A-E
    row = models.PositiveSmallIntegerField()  # 1-5
    is_transfer_point = models.BooleanField(default=False)

    class Meta:
        ordering = ["row", "column"]

    def __str__(self):
        return self.code


class Pallet(models.Model):
    IN_STOCK = "in_stock"
    REMOVED = "removed"
    STATUS_CHOICES = [(IN_STOCK, "In stock"), (REMOVED, "Removed")]

    pallet_number = models.CharField(max_length=50)
    barcode = models.CharField(max_length=64)
    item_name = models.CharField(max_length=120)
    quantity = models.PositiveIntegerField()
    # Last known storage location. Kept after unload so history stays readable.
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="pallets")
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=IN_STOCK)
    loaded_by = models.ForeignKey("User", null=True, on_delete=models.SET_NULL, related_name="+")
    loaded_at = models.DateTimeField(auto_now_add=True)
    unloaded_by = models.ForeignKey("User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    unloaded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-loaded_at"]
        constraints = [
            # The database is the last line of defence against two concurrent loads.
            models.UniqueConstraint(
                fields=["location"], condition=Q(status="in_stock"), name="one_active_pallet_per_location"
            ),
            models.UniqueConstraint(
                fields=["pallet_number"], condition=Q(status="in_stock"), name="unique_active_pallet_number"
            ),
            models.UniqueConstraint(
                fields=["barcode"], condition=Q(status="in_stock"), name="unique_active_barcode"
            ),
            models.CheckConstraint(condition=Q(quantity__gt=0), name="pallet_quantity_positive"),
        ]

    def __str__(self):
        return f"{self.pallet_number} @ {self.location.code}"


class StockEvent(models.Model):
    LOAD = "load"
    UNLOAD = "unload"
    TYPE_CHOICES = [(LOAD, "Load"), (UNLOAD, "Unload")]

    event_type = models.CharField(max_length=10, choices=TYPE_CHOICES)
    pallet = models.ForeignKey(Pallet, on_delete=models.CASCADE, related_name="events")
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="+")
    user = models.ForeignKey("User", null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]


class Shuttle(models.Model):
    identifier = models.CharField(max_length=20, unique=True)
    status = models.CharField(max_length=20, default="idle")
    battery_percent = models.PositiveSmallIntegerField(default=100)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(battery_percent__lte=100), name="battery_max_100")]


class OccupancySnapshot(models.Model):
    """End-of-day occupancy for one UTC date. Today's value is computed live, not stored."""

    date = models.DateField(unique=True)
    occupied = models.PositiveSmallIntegerField()
    free = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ["date"]
