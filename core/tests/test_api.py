import os
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.test import TestCase
from rest_framework.test import APIClient

from core.models import Location, OccupancySnapshot, Pallet, User

ENV = {
    "EVAL_ADMIN_PASSWORD": "admin-pass-12345",
    "EVAL_AUDITOR_PASSWORD": "auditor-pass-12345",
    "EVAL_TECHNICIAN_PASSWORD": "tech-pass-123456",
}
LOAD = {"pallet_number": "P-1", "barcode": "B-1", "item_name": "Widgets", "quantity": 5, "location": "B2"}


def seed():
    with mock.patch.dict(os.environ, ENV):
        call_command("seed_demo", stdout=StringIO())


class ApiTestBase(TestCase):
    def setUp(self):
        seed()
        Pallet.objects.all().delete()  # start each test with an empty warehouse

    def client_for(self, username, password):
        client = APIClient()
        res = client.post("/api/auth/login/", {"username": username, "password": password}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        client.credentials(HTTP_AUTHORIZATION=f"Token {res.data['token']}")
        return client

    @property
    def admin(self):
        return self.client_for("demo_admin", ENV["EVAL_ADMIN_PASSWORD"])

    @property
    def auditor(self):
        return self.client_for("demo_auditor", ENV["EVAL_AUDITOR_PASSWORD"])

    @property
    def tech(self):
        return self.client_for("demo_technician", ENV["EVAL_TECHNICIAN_PASSWORD"])


class PermissionTests(ApiTestBase):
    def test_unauthenticated_is_401(self):
        for url in ["/api/locations/", "/api/shuttle/", "/api/dashboard/summary/", "/api/users/"]:
            self.assertEqual(APIClient().get(url).status_code, 401, url)

    def test_health_needs_no_auth(self):
        self.assertEqual(APIClient().get("/health/").status_code, 200)

    def test_everyone_can_read_map_pallets_and_shuttle(self):
        for client in (self.admin, self.auditor, self.tech):
            for url in ["/api/locations/", "/api/pallets/", "/api/shuttle/"]:
                self.assertEqual(client.get(url).status_code, 200, url)

    def test_auditor_cannot_load_or_unload(self):
        client = self.auditor
        self.assertEqual(client.post("/api/pallets/load/", LOAD, format="json").status_code, 403)
        self.assertEqual(client.post("/api/locations/B2/unload/").status_code, 403)

    def test_technician_cannot_use_dashboard_or_user_admin(self):
        client = self.tech
        self.assertEqual(client.get("/api/dashboard/summary/").status_code, 403)
        self.assertEqual(client.get("/api/dashboard/history/").status_code, 403)
        self.assertEqual(client.get("/api/users/").status_code, 403)
        self.assertEqual(client.post("/api/users/", {}, format="json").status_code, 403)

    def test_auditor_can_use_dashboard_but_not_user_admin(self):
        client = self.auditor
        self.assertEqual(client.get("/api/dashboard/summary/").status_code, 200)
        self.assertEqual(client.get("/api/users/").status_code, 403)

    def test_admin_can_do_everything(self):
        client = self.admin
        self.assertEqual(client.get("/api/dashboard/summary/").status_code, 200)
        self.assertEqual(client.get("/api/users/").status_code, 200)
        self.assertEqual(client.post("/api/pallets/load/", LOAD, format="json").status_code, 201)


class LoadUnloadTests(ApiTestBase):
    def test_load_then_unload(self):
        client = self.tech
        res = client.post("/api/pallets/load/", LOAD, format="json")
        self.assertEqual(res.status_code, 201)
        loc = client.get("/api/locations/B2/").data
        self.assertEqual(loc["state"], "occupied")
        self.assertEqual(loc["pallet"]["pallet_number"], "P-1")

        res = client.post("/api/locations/B2/unload/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(client.get("/api/locations/B2/").data["state"], "free")
        self.assertEqual(Pallet.objects.get(pallet_number="P-1").status, Pallet.REMOVED)

    def test_cannot_load_into_occupied_location(self):
        client = self.tech
        client.post("/api/pallets/load/", LOAD, format="json")
        other = {**LOAD, "pallet_number": "P-2", "barcode": "B-2"}
        res = client.post("/api/pallets/load/", other, format="json")
        self.assertEqual(res.status_code, 409)

    def test_cannot_load_into_transfer_point_or_unknown_location(self):
        client = self.tech
        for code in ("A1", "Z9"):
            res = client.post("/api/pallets/load/", {**LOAD, "location": code}, format="json")
            self.assertEqual(res.status_code, 400, code)
            self.assertIn("location", res.data["errors"])

    def test_duplicate_pallet_number_or_barcode_rejected_while_in_stock(self):
        client = self.tech
        client.post("/api/pallets/load/", LOAD, format="json")
        res = client.post("/api/pallets/load/", {**LOAD, "location": "C3"}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertIn("pallet_number", res.data["errors"])
        self.assertIn("barcode", res.data["errors"])

    def test_identifiers_reusable_after_unload(self):
        client = self.tech
        client.post("/api/pallets/load/", LOAD, format="json")
        client.post("/api/locations/B2/unload/")
        res = client.post("/api/pallets/load/", {**LOAD, "location": "C3"}, format="json")
        self.assertEqual(res.status_code, 201)

    def test_validation_errors(self):
        client = self.tech
        bad = [
            {"quantity": 0}, {"quantity": -3}, {"quantity": 10001}, {"quantity": "abc"},
            {"pallet_number": ""}, {"barcode": "has space"}, {"item_name": "   "},
        ]
        for patch in bad:
            res = client.post("/api/pallets/load/", {**LOAD, **patch}, format="json")
            self.assertEqual(res.status_code, 400, patch)
            self.assertEqual(res.data["detail"], "Validation failed.")
        self.assertEqual(client.post("/api/pallets/load/", {}, format="json").status_code, 400)
        self.assertEqual(Pallet.objects.count(), 0)

    def test_unload_empty_location_is_409_and_transfer_point_is_400(self):
        client = self.tech
        self.assertEqual(client.post("/api/locations/B2/unload/").status_code, 409)
        self.assertEqual(client.post("/api/locations/A1/unload/").status_code, 400)
        self.assertEqual(client.post("/api/locations/Z9/unload/").status_code, 404)

    def test_location_lowercase_accepted(self):
        res = self.tech.post("/api/pallets/load/", {**LOAD, "location": "b2"}, format="json")
        self.assertEqual(res.status_code, 201)

    def test_database_constraint_blocks_second_active_pallet_in_a_location(self):
        from django.db import IntegrityError, transaction

        self.tech.post("/api/pallets/load/", LOAD, format="json")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Pallet.objects.create(
                pallet_number="X", barcode="Y", item_name="Z", quantity=1, location=Location.objects.get(code="B2")
            )

    def test_map_has_25_cells_with_one_transfer_point(self):
        data = self.tech.get("/api/locations/").data
        self.assertEqual(len(data), 25)
        self.assertEqual([c["code"] for c in data if c["state"] == "transfer"], ["A1"])


class DashboardTests(ApiTestBase):
    def test_summary_counts_follow_stock(self):
        self.tech.post("/api/pallets/load/", LOAD, format="json")
        data = self.auditor.get("/api/dashboard/summary/").data
        self.assertEqual((data["occupied"], data["free"], data["capacity"]), (1, 23, 24))

    def test_history_has_seven_days_with_live_today(self):
        data = self.auditor.get("/api/dashboard/history/").data
        self.assertEqual(len(data), 7)
        self.assertEqual(data[-1]["source"], "live")
        self.assertTrue(all(p["occupied"] + p["free"] == 24 for p in data))
        self.assertEqual(sum(1 for p in data if p["source"] == "snapshot"), 6)


class UserAdminTests(ApiTestBase):
    def test_create_user_and_login(self):
        res = self.admin.post(
            "/api/users/", {"username": "new_tech", "password": "a-long-pass-99", "role": "technician"}, format="json"
        )
        self.assertEqual(res.status_code, 201)
        self.client_for("new_tech", "a-long-pass-99")

    def test_cannot_create_admin_or_weak_password_or_duplicate(self):
        admin = self.admin
        self.assertEqual(
            admin.post("/api/users/", {"username": "x1", "password": "a-long-pass-99", "role": "admin"}, format="json").status_code, 400
        )
        self.assertEqual(
            admin.post("/api/users/", {"username": "x2", "password": "short", "role": "auditor"}, format="json").status_code, 400
        )
        self.assertEqual(
            admin.post("/api/users/", {"username": "DEMO_AUDITOR", "password": "a-long-pass-99", "role": "auditor"}, format="json").status_code, 400
        )

    def test_deactivate_revokes_access_immediately(self):
        tech = self.tech
        target = User.objects.get(username="demo_technician")
        res = self.admin.patch(f"/api/users/{target.id}/", {"is_active": False}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(tech.get("/api/locations/").status_code, 401)  # old token no longer works
        bad = APIClient().post(
            "/api/auth/login/", {"username": "demo_technician", "password": ENV["EVAL_TECHNICIAN_PASSWORD"]}, format="json"
        )
        self.assertEqual(bad.status_code, 400)

    def test_change_role(self):
        target = User.objects.get(username="demo_technician")
        self.admin.patch(f"/api/users/{target.id}/", {"role": "auditor"}, format="json")
        self.assertEqual(self.tech.post("/api/pallets/load/", LOAD, format="json").status_code, 403)

    def test_admin_account_cannot_be_demoted_or_deactivated(self):
        me = User.objects.get(username="demo_admin")
        admin = self.admin
        self.assertEqual(admin.patch(f"/api/users/{me.id}/", {"is_active": False}, format="json").status_code, 409)
        self.assertEqual(admin.patch(f"/api/users/{me.id}/", {"role": "auditor"}, format="json").status_code, 409)

    def test_reset_password(self):
        target = User.objects.get(username="demo_auditor")
        res = self.admin.post(f"/api/users/{target.id}/reset-password/", {"password": "brand-new-pass-1"}, format="json")
        self.assertEqual(res.status_code, 204)
        self.client_for("demo_auditor", "brand-new-pass-1")


class SessionTests(ApiTestBase):
    def login(self, username="demo_technician", password=ENV["EVAL_TECHNICIAN_PASSWORD"]):
        res = APIClient().post("/api/auth/login/", {"username": username, "password": password}, format="json")
        self.assertEqual(res.status_code, 200)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Token {res.data['token']}")
        return res.data["token"], client

    def test_each_login_gets_its_own_token(self):
        first, a = self.login()
        second, b = self.login()
        self.assertNotEqual(first, second)
        self.assertEqual(a.get("/api/auth/me/").status_code, 200)
        self.assertEqual(b.get("/api/auth/me/").status_code, 200)

    def test_logout_ends_only_that_session(self):
        _, phone = self.login()
        _, laptop = self.login()
        self.assertEqual(phone.post("/api/auth/logout/").status_code, 204)
        self.assertEqual(phone.get("/api/auth/me/").status_code, 401)
        self.assertEqual(laptop.get("/api/auth/me/").status_code, 200)

    def test_password_reset_and_deactivation_end_every_session(self):
        target = User.objects.get(username="demo_technician")
        _, a = self.login()
        _, b = self.login()
        self.admin.post(f"/api/users/{target.id}/reset-password/", {"password": "brand-new-pass-1"}, format="json")
        self.assertEqual(a.get("/api/auth/me/").status_code, 401)
        self.assertEqual(b.get("/api/auth/me/").status_code, 401)

        _, c = self.login(password="brand-new-pass-1")
        self.admin.patch(f"/api/users/{target.id}/", {"is_active": False}, format="json")
        self.assertEqual(c.get("/api/auth/me/").status_code, 401)
        self.assertEqual(target.session_tokens.count(), 0)

    def test_expired_token_is_rejected_and_removed(self):
        from datetime import timedelta

        from django.utils import timezone

        from core.models import SessionToken

        key, client = self.login()
        SessionToken.objects.filter(key=key).update(created=timezone.now() - timedelta(days=30))
        res = client.get("/api/auth/me/")
        self.assertEqual(res.status_code, 401)
        self.assertFalse(SessionToken.objects.filter(key=key).exists())

    def test_garbage_token_is_401(self):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION="Token not-a-real-token")
        self.assertEqual(client.get("/api/locations/").status_code, 401)


class SeedTests(ApiTestBase):
    def test_seed_is_idempotent_and_keeps_existing_data(self):
        self.tech.post("/api/pallets/load/", LOAD, format="json")
        users, snaps = User.objects.count(), OccupancySnapshot.objects.count()
        seed()
        seed()
        self.assertEqual(User.objects.count(), users)
        self.assertEqual(OccupancySnapshot.objects.count(), snaps)
        self.assertEqual(Location.objects.count(), 25)
        self.assertEqual(Pallet.objects.count(), 1)  # no sample pallets added to a non-empty warehouse

    def test_seed_requires_passwords(self):
        from django.core.management.base import CommandError

        with mock.patch.dict(os.environ, {}, clear=False):
            for key in ENV:
                os.environ.pop(key, None)
            with self.assertRaises(CommandError):
                call_command("seed_demo", stdout=StringIO())
