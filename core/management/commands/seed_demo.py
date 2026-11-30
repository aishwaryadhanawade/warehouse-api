"""Idempotent demo data: locations, shuttle, demo accounts, sample pallets and 6 days of history.

Safe to run repeatedly. It only touches the three demo usernames (password and role are
re-applied each run), never deletes anything, and only inserts sample pallets into an
empty warehouse.

Reads: EVAL_ADMIN_USERNAME/PASSWORD, EVAL_AUDITOR_USERNAME/PASSWORD,
       EVAL_TECHNICIAN_USERNAME/PASSWORD (usernames default to demo_admin etc.).
"""
import os
from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from core.models import (
    STORAGE_CAPACITY, Location, OccupancySnapshot, Pallet, Shuttle, StockEvent, User,
)

ACCOUNTS = [
    ("ADMIN", User.ADMIN, "demo_admin"),
    ("AUDITOR", User.AUDITOR, "demo_auditor"),
    ("TECHNICIAN", User.TECHNICIAN, "demo_technician"),
]

# End-of-day occupied counts for the six days before today (oldest first). Fixed, so
# every fresh database gets identical history. Today's point is always live.
HISTORY = [5, 7, 9, 8, 10, 9]

SAMPLE_PALLETS = [
    ("PLT-1001", "BC-1001", "Steel bolts M8", 400, "B2"),
    ("PLT-1002", "BC-1002", "Copper wire 2mm", 120, "C3"),
    ("PLT-1003", "BC-1003", "LED panels", 60, "D4"),
    ("PLT-1004", "BC-1004", "Packing tape", 900, "E5"),
    ("PLT-1005", "BC-1005", "Safety gloves", 350, "B5"),
    ("PLT-1006", "BC-1006", "Hydraulic hose", 75, "E1"),
    ("PLT-1007", "BC-1007", "Bearings 6204", 500, "A5"),
    ("PLT-1008", "BC-1008", "Cable ties", 1500, "C1"),
]


class Command(BaseCommand):
    help = "Create/refresh demo accounts and sample warehouse data (idempotent)."

    def handle(self, *args, **options):
        creds = self._read_credentials()
        with transaction.atomic():
            self._seed_locations()
            Shuttle.objects.get_or_create(identifier="SH-01", defaults={"status": "idle", "battery_percent": 87})
            users = self._seed_users(creds)
            self._seed_pallets(users[User.TECHNICIAN])
            self._seed_history()
        self.stdout.write(self.style.SUCCESS("Demo data ready."))

    def _read_credentials(self):
        creds, missing = [], []
        for key, role, default_name in ACCOUNTS:
            username = os.environ.get(f"EVAL_{key}_USERNAME") or default_name
            password = os.environ.get(f"EVAL_{key}_PASSWORD")
            if not password:
                missing.append(f"EVAL_{key}_PASSWORD")
            creds.append((role, username, password))
        if missing:
            raise CommandError("Missing environment variables: " + ", ".join(missing))
        return creds

    def _seed_locations(self):
        for row in range(1, 6):
            for column in "ABCDE":
                Location.objects.get_or_create(
                    code=f"{column}{row}",
                    defaults={"column": column, "row": row, "is_transfer_point": column == "A" and row == 1},
                )

    def _seed_users(self, creds):
        users = {}
        for role, username, password in creds:
            user, _ = User.objects.get_or_create(username=username, defaults={"role": role})
            user.role = role
            user.is_active = True
            user.set_password(password)
            user.save()
            users[role] = user
        return users

    def _seed_pallets(self, technician):
        if Pallet.objects.exists():
            return  # never touch a warehouse that already has data
        for number, barcode, item, qty, code in SAMPLE_PALLETS:
            location = Location.objects.get(code=code)
            pallet = Pallet.objects.create(
                pallet_number=number, barcode=barcode, item_name=item, quantity=qty,
                location=location, loaded_by=technician,
            )
            StockEvent.objects.create(event_type=StockEvent.LOAD, pallet=pallet, location=location, user=technician)

    def _seed_history(self):
        today = timezone.now().date()
        for index, occupied in enumerate(HISTORY):
            day = today - timedelta(days=len(HISTORY) - index)
            OccupancySnapshot.objects.get_or_create(
                date=day, defaults={"occupied": occupied, "free": STORAGE_CAPACITY - occupied}
            )
