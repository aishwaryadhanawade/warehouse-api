"""Warehouse business rules. Views stay thin; all state changes happen here, atomically."""
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import Count, Prefetch, Sum
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

from .exceptions import Conflict
from .models import STORAGE_CAPACITY, Location, OccupancySnapshot, Pallet, StockEvent


def locations_with_pallets():
    active = Pallet.objects.filter(status=Pallet.IN_STOCK).select_related("loaded_by", "location")
    return Location.objects.prefetch_related(Prefetch("pallets", queryset=active, to_attr="active_pallets"))


def load_pallet(*, user, pallet_number, barcode, item_name, quantity, location_code) -> Pallet:
    """Palletise at A1 and shuttle to ``location_code`` as one atomic step."""
    try:
        with transaction.atomic():
            # Row lock on Postgres; SQLite serialises writers anyway.
            location = Location.objects.select_for_update().get(code=location_code)
            if Pallet.objects.filter(location=location, status=Pallet.IN_STOCK).exists():
                raise Conflict(f"Location {location.code} is already occupied.")

            errors = {}
            if Pallet.objects.filter(pallet_number=pallet_number, status=Pallet.IN_STOCK).exists():
                errors["pallet_number"] = ["A pallet with this number is already in the warehouse."]
            if Pallet.objects.filter(barcode=barcode, status=Pallet.IN_STOCK).exists():
                errors["barcode"] = ["A pallet with this barcode is already in the warehouse."]
            if errors:
                raise ValidationError(errors)

            pallet = Pallet.objects.create(
                pallet_number=pallet_number, barcode=barcode, item_name=item_name,
                quantity=quantity, location=location, loaded_by=user,
            )
            StockEvent.objects.create(event_type=StockEvent.LOAD, pallet=pallet, location=location, user=user)
            return pallet
    except IntegrityError:
        # A concurrent request won the race and the DB constraint caught us.
        raise Conflict("The location or pallet identifiers were taken by a concurrent operation. Refresh and retry.")


def unload_location(*, user, location_code) -> Pallet:
    """Return the pallet at ``location_code`` to A1 and remove it from stock."""
    with transaction.atomic():
        try:
            location = Location.objects.select_for_update().get(code=location_code.upper())
        except Location.DoesNotExist:
            raise NotFound(f"Location {location_code} does not exist.")
        if location.is_transfer_point:
            raise ValidationError({"location": ["A1 is the transfer point; there is nothing to unload."]})
        pallet = Pallet.objects.select_for_update().filter(location=location, status=Pallet.IN_STOCK).first()
        if pallet is None:
            raise Conflict(f"Location {location.code} is already empty.")
        pallet.status = Pallet.REMOVED
        pallet.unloaded_by = user
        pallet.unloaded_at = timezone.now()
        pallet.save(update_fields=["status", "unloaded_by", "unloaded_at"])
        StockEvent.objects.create(event_type=StockEvent.UNLOAD, pallet=pallet, location=location, user=user)
        return pallet


def occupied_count() -> int:
    return Pallet.objects.filter(status=Pallet.IN_STOCK).count()


def summary() -> dict:
    occupied = occupied_count()
    stock = Pallet.objects.filter(status=Pallet.IN_STOCK)
    agg = stock.aggregate(total_quantity=Sum("quantity"), distinct_items=Count("item_name", distinct=True))
    return {
        "capacity": STORAGE_CAPACITY,
        "occupied": occupied,
        "free": STORAGE_CAPACITY - occupied,
        "occupancy_percent": round(occupied * 100 / STORAGE_CAPACITY, 1),
        "total_quantity": agg["total_quantity"] or 0,
        "distinct_items": agg["distinct_items"] or 0,
    }


def history(days: int = 7) -> list[dict]:
    """Daily points, oldest first. Past days come from stored snapshots, today is live."""
    today = timezone.now().date()
    start = today - timedelta(days=days - 1)
    snapshots = {s.date: s for s in OccupancySnapshot.objects.filter(date__gte=start, date__lt=today)}
    points = []
    for offset in range(days):
        day = start + timedelta(days=offset)
        if day == today:
            occupied = occupied_count()
            points.append({"date": day, "occupied": occupied, "free": STORAGE_CAPACITY - occupied, "source": "live"})
        elif day in snapshots:
            snap = snapshots[day]
            points.append({"date": day, "occupied": snap.occupied, "free": snap.free, "source": "snapshot"})
        else:
            points.append({"date": day, "occupied": None, "free": None, "source": "missing"})
    return points
