"""Store today's occupancy snapshot. Run daily at the end of the UTC day (cron / scheduler)."""
from django.core.management.base import BaseCommand
from django.utils import timezone

from core.models import STORAGE_CAPACITY, OccupancySnapshot
from core.services import occupied_count


class Command(BaseCommand):
    help = "Record today's end-of-day occupancy snapshot (idempotent per date)."

    def handle(self, *args, **options):
        occupied = occupied_count()
        OccupancySnapshot.objects.update_or_create(
            date=timezone.now().date(),
            defaults={"occupied": occupied, "free": STORAGE_CAPACITY - occupied},
        )
        self.stdout.write(self.style.SUCCESS(f"Snapshot saved: {occupied} occupied."))
