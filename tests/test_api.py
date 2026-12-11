"""Automated integration tests for the Tether backend API."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = str(Path(__file__).resolve().parent.parent)
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from backend import create_app
from backend.config import TestConfig


class TetherApiTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self._tmp.close()
        self.app = create_app(
            config_class=TestConfig,
            config_overrides={"DATABASE_PATH": self._tmp.name},
        )
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        if os.path.exists(self._tmp.name):
            os.remove(self._tmp.name)

    def _register_and_headers(
        self,
        email: str = "owner@example.com",
        role: str = "pet_owner",
        name: str = "Alex Rivera",
        password: str = "SecurePass123!",
    ) -> tuple[dict, dict]:
        res = self.client.post(
            "/api/auth/register",
            json={
                "name": name,
                "email": email,
                "phone": "555-1000",
                "password": password,
                "role": role,
            },
        )
        self.assertEqual(res.status_code, 201, res.get_json())
        body = res.get_json()
        return body["user"], {"Authorization": f"Bearer {body['token']}"}

    def _login_headers(self, email: str, password: str) -> dict:
        res = self.client.post("/api/auth/login", json={"email": email, "password": password})
        self.assertEqual(res.status_code, 200, res.get_json())
        return {"Authorization": f"Bearer {res.get_json()['token']}"}

    def _admin_headers(self) -> dict:
        return self._login_headers("admin@tether.vet", "TetherAdmin123!")

    def _clinic_manager_headers(self) -> dict:
        return self._login_headers("manager@tether.vet", "TetherManager123!")

    def _finance_headers(self) -> dict:
        return self._login_headers("finance@tether.vet", "TetherFinance123!")

    def _staff_headers(self) -> dict:
        return self._login_headers("staff@tether.vet", "TetherStaff123!")

    def _supplier_headers(self) -> dict:
        return self._login_headers("supplier@tether.vet", "TetherSupply123!")

    # --- Health, Services & Static Frontend ---

    def test_health_and_services_catalog(self) -> None:
        health = self.client.get("/api/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.get_json()["status"], "ok")

        services = self.client.get("/api/services")
        self.assertEqual(services.status_code, 200)
        items = services.get_json()["services"]
        self.assertEqual(len(items), 6)

    def test_static_frontend_serving(self) -> None:
        for path in (
            "/",
            "/index.html",
            "/services.html",
            "/about.html",
            "/contact.html",
            "/vets.html",
            "/appointments.html",
            "/resources.html",
            "/emergency.html",
            "/account.html",
            "/admin.html",
            "/records.html",
            "/customer-login.html",
            "/admin-login.html",
            "/clinic-manager-login.html",
            "/finance-login.html",
            "/staff-login.html",
            "/supplier-login.html",
            "/styles.css",
            "/tether-app.js",
        ):
            with self.client.get(path) as res:
                self.assertEqual(res.status_code, 200, f"Expected 200 for {path}")
        with self.client.get("/images/Tether.png") as img:
            self.assertEqual(img.status_code, 200)

    # --- Auth ---

    def test_auth_lifecycle(self) -> None:
        user, headers = self._register_and_headers()
        self.assertEqual(user["role"], "pet_owner")

        dup = self.client.post(
            "/api/auth/register",
            json={"name": "Dup", "email": "owner@example.com", "password": "Password123!"},
        )
        self.assertEqual(dup.status_code, 409)

        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)
        me = self.client.get("/api/auth/me", headers=headers)
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.get_json()["user"]["email"], "owner@example.com")

        bad_login = self.client.post(
            "/api/auth/login",
            json={"email": "owner@example.com", "password": "wrongpassword"},
        )
        self.assertEqual(bad_login.status_code, 401)

    # --- Pets CRUD & Authorization ---

    def test_pets_crud_and_isolation(self) -> None:
        _, owner1_headers = self._register_and_headers("owner1@example.com")
        _, owner2_headers = self._register_and_headers("owner2@example.com")

        created = self.client.post(
            "/api/pets",
            headers=owner1_headers,
            json={"name": "Milo", "species": "Dog", "breed": "Beagle", "age_years": 3.5, "weight_kg": 11.2},
        )
        self.assertEqual(created.status_code, 201)
        pet_id = created.get_json()["pet"]["id"]

        self.assertEqual(self.client.get(f"/api/pets/{pet_id}", headers=owner2_headers).status_code, 403)
        self.assertEqual(
            self.client.put(f"/api/pets/{pet_id}", headers=owner2_headers, json={"name": "Hacked"}).status_code,
            403,
        )

        upd = self.client.patch(
            f"/api/pets/{pet_id}",
            headers=owner1_headers,
            json={"weight_kg": 11.8, "medical_notes": "Allergic to chicken"},
        )
        self.assertEqual(upd.status_code, 200)
        self.assertEqual(upd.get_json()["pet"]["weight_kg"], 11.8)

        delete = self.client.delete(f"/api/pets/{pet_id}", headers=owner1_headers)
        self.assertEqual(delete.status_code, 200)
        self.assertEqual(self.client.get(f"/api/pets/{pet_id}", headers=owner1_headers).status_code, 404)

    # --- Veterinary Directory & Reviews ---

    def test_vets_directory_filters_and_reviews(self) -> None:
        all_vets = self.client.get("/api/vets")
        self.assertEqual(all_vets.status_code, 200)
        self.assertGreaterEqual(all_vets.get_json()["count"], 5)

        er_vets = self.client.get("/api/vets?emergency=true")
        self.assertEqual(er_vets.status_code, 200)
        self.assertTrue(all(v["offers_emergency"] for v in er_vets.get_json()["vets"]))

        rev = self.client.post(
            "/api/vets/4/reviews",
            json={"reviewer_name": "Taylor S.", "rating": 5, "comment": "Fantastic exotic vet care!"},
        )
        self.assertEqual(rev.status_code, 201)
        self.assertEqual(rev.get_json()["review_count"], 2)
        self.assertAlmostEqual(rev.get_json()["avg_rating"], 4.5, places=2)

    # --- Appointments: Sign-In, Clinic Manager Doctor Assignment, Finance Payment Links, Progress & Receipts ---

    def test_booking_requires_signin_and_generates_separate_receipts(self) -> None:
        # 1. Unauthenticated booking MUST be rejected (401)
        unauth = self.client.post(
            "/api/appointments",
            json={
                "vet_id": 1,
                "owner_name": "Guest User",
                "owner_email": "guest@example.com",
                "owner_phone": "555-9999",
                "pet_name": "Max",
                "pet_species": "Dog",
                "service_type": "in_clinic",
                "scheduled_at": "2026-12-20T14:00:00",
                "reason": "Annual exam",
            },
        )
        self.assertEqual(unauth.status_code, 401)

        _, headers = self._register_and_headers("booker@example.com")
        _, other_headers = self._register_and_headers("other@example.com")
        cm_headers = self._clinic_manager_headers()
        fin_headers = self._finance_headers()

        pet_id = self.client.post(
            "/api/pets", headers=headers, json={"name": "Luna", "species": "Cat"}
        ).get_json()["pet"]["id"]

        # 2. Customer submits booking request -> Step 1: requested, unpaid, NO payment link yet!
        booked = self.client.post(
            "/api/appointments",
            headers=headers,
            json={
                "vet_id": 1,
                "pet_id": pet_id,
                "service_type": "telemedicine",
                "payment_method": "mpesa",
                "scheduled_at": "2026-12-20T14:00:00",
                "reason": "Mild sneezing follow-up",
            },
        )
        self.assertEqual(booked.status_code, 201, booked.get_json())
        appt = booked.get_json()["appointment"]
        self.assertEqual(appt["workflow_stage"], "requested")
        self.assertEqual(appt["payment_status"], "unpaid")
        self.assertEqual(appt["booking_payment_url"], "")
        self.assertFalse(appt["progress"]["booking_link_ready"])
        self.assertEqual(appt["progress"]["current_step"], 1)

        # Customer CANNOT pay before Finance sends the link (403)
        self.assertEqual(
            self.client.post(f"/api/appointments/{appt['id']}/pay-booking", headers=headers).status_code,
            403,
        )
        # Finance CANNOT assign a doctor (403) and CANNOT send booking link before doctor is assigned (400)
        self.assertEqual(
            self.client.post(f"/api/appointments/{appt['id']}/assign-doctor", headers=fin_headers, json={"vet_id": 1}).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(f"/api/appointments/{appt['id']}/send-payment-link", headers=fin_headers, json={"link_type": "booking"}).status_code,
            400,
        )

        # 3. Clinic Manager assigns doctor -> Step 2: doctor_assigned (still no payment link yet)
        assigned = self.client.post(
            f"/api/appointments/{appt['id']}/assign-doctor",
            headers=cm_headers,
            json={"vet_id": 1, "assignment_notes": "Assigned Dr. Okafor"},
        )
        self.assertEqual(assigned.status_code, 200, assigned.get_json())
        assigned_appt = assigned.get_json()["appointment"]
        self.assertEqual(assigned_appt["workflow_stage"], "doctor_assigned")
        self.assertEqual(assigned_appt["progress"]["current_step"], 2)
        self.assertEqual(assigned_appt["booking_payment_url"], "")

        # Clinic Manager CANNOT send payment links (403)
        self.assertEqual(
            self.client.post(f"/api/appointments/{appt['id']}/send-payment-link", headers=cm_headers, json={"link_type": "booking"}).status_code,
            403,
        )

        # 4. Finance Manager sends Booking Fee Payment Link -> Step 3: booking_link_sent (Customer now sees link!)
        sent_bk = self.client.post(
            f"/api/appointments/{appt['id']}/send-payment-link",
            headers=fin_headers,
            json={"link_type": "booking"},
        )
        self.assertEqual(sent_bk.status_code, 200, sent_bk.get_json())
        bk_link_appt = sent_bk.get_json()["appointment"]
        self.assertEqual(bk_link_appt["workflow_stage"], "booking_link_sent")
        self.assertEqual(bk_link_appt["progress"]["current_step"], 3)
        self.assertTrue(bk_link_appt["progress"]["booking_link_ready"])
        self.assertIn("pay_token=PAY-BK-", bk_link_appt["booking_payment_url"])

        # 5. Customer pays Booking Fee via link -> Step 4: booking_paid + Booking Receipt ready
        paid_bk = self.client.post(
            f"/api/appointments/{appt['id']}/pay-booking",
            headers=headers,
            json={"payment_method": "mpesa"},
        )
        self.assertEqual(paid_bk.status_code, 200, paid_bk.get_json())
        bk_appt = paid_bk.get_json()["appointment"]
        self.assertEqual(bk_appt["workflow_stage"], "booking_paid")
        self.assertEqual(bk_appt["progress"]["current_step"], 4)
        self.assertEqual(bk_appt["booking_fee"], 15.0)
        self.assertEqual(bk_appt["consultation_fee"], 55.0)
        self.assertEqual(bk_appt["amount_paid"], 15.0)
        self.assertEqual(bk_appt["balance_due"], 55.0)
        self.assertTrue(bk_appt["booking_receipt_number"].startswith("RCP-BK-"))

        # Booking Fee Receipt downloadable; another user forbidden (403)
        bk_html = self.client.get(f"/api/appointments/{appt['id']}/receipt/booking", headers=headers)
        self.assertEqual(bk_html.status_code, 200)
        self.assertIn("Tether-Booking-Fee-Receipt-", bk_html.headers["Content-Disposition"])
        self.assertEqual(
            self.client.get(f"/api/appointments/{appt['id']}/receipt/booking", headers=other_headers).status_code,
            403,
        )

        # Full payment & full receipt blocked until Finance sends full payment link!
        self.assertEqual(
            self.client.post(f"/api/appointments/{appt['id']}/pay-full", headers=headers).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(f"/api/appointments/{appt['id']}/receipt/full", headers=headers).status_code,
            400,
        )

        # 6. Finance Manager sends Full Balance Payment Link -> Step 5: full_link_sent
        sent_fl = self.client.post(
            f"/api/appointments/{appt['id']}/send-payment-link",
            headers=fin_headers,
            json={"link_type": "full"},
        )
        self.assertEqual(sent_fl.status_code, 200, sent_fl.get_json())
        fl_link_appt = sent_fl.get_json()["appointment"]
        self.assertEqual(fl_link_appt["workflow_stage"], "full_link_sent")
        self.assertEqual(fl_link_appt["progress"]["current_step"], 5)
        self.assertTrue(fl_link_appt["progress"]["full_link_ready"])
        self.assertIn("pay_token=PAY-FL-", fl_link_appt["full_payment_url"])

        # 7. Customer pays Full Balance -> Step 6: fully_paid (100%) + Full Payment Receipt downloadable!
        paid = self.client.post(
            f"/api/appointments/{appt['id']}/pay-full",
            headers=headers,
            json={"payment_method": "card"},
        )
        self.assertEqual(paid.status_code, 200, paid.get_json())
        paid_appt = paid.get_json()["appointment"]
        self.assertEqual(paid_appt["workflow_stage"], "fully_paid")
        self.assertEqual(paid_appt["progress"]["current_step"], 6)
        self.assertEqual(paid_appt["progress"]["percent"], 100)
        self.assertEqual(paid_appt["payment_status"], "fully_paid")
        self.assertEqual(paid_appt["balance_due"], 0.0)
        self.assertEqual(paid_appt["amount_paid"], 70.0)
        self.assertTrue(paid_appt["full_receipt_number"].startswith("RCP-FL-"))

        full_html = self.client.get(f"/api/appointments/{appt['id']}/receipt/full", headers=headers)
        self.assertEqual(full_html.status_code, 200)
        self.assertIn("Tether-Full-Payment-Receipt-", full_html.headers["Content-Disposition"])
        self.assertIn("PAID IN FULL", full_html.get_data(as_text=True))

        # Double-booking same vet & time rejected with 409
        conflict = self.client.post(
            "/api/appointments",
            headers=other_headers,
            json={
                "vet_id": 1,
                "pet_name": "Rocky",
                "pet_species": "Dog",
                "service_type": "in_clinic",
                "scheduled_at": "2026-12-20T14:00:00",
                "reason": "Wellness visit",
            },
        )
        self.assertEqual(conflict.status_code, 409)

    # --- Role-Based Dashboard (Admin, Staff, Medical Suppliers) ---

    def test_dashboard_roles_supplies_and_orders(self) -> None:
        _, owner_headers = self._register_and_headers("plainowner@example.com")
        admin_headers = self._admin_headers()
        staff_headers = self._staff_headers()
        supplier_headers = self._supplier_headers()

        # Pet owner forbidden from dashboard
        self.assertEqual(self.client.get("/api/dashboard/overview", headers=owner_headers).status_code, 403)

        # Admin, Staff, and Medical Supplier each get role-appropriate overviews
        admin_ov = self.client.get("/api/dashboard/overview", headers=admin_headers)
        self.assertEqual(admin_ov.status_code, 200)
        self.assertIn("users_total", admin_ov.get_json()["overview"])

        staff_ov = self.client.get("/api/dashboard/overview", headers=staff_headers)
        self.assertEqual(staff_ov.status_code, 200)
        self.assertIn("appointments_total", staff_ov.get_json()["overview"])
        self.assertNotIn("users_total", staff_ov.get_json()["overview"])

        sup_ov = self.client.get("/api/dashboard/overview", headers=supplier_headers)
        self.assertEqual(sup_ov.status_code, 200)
        self.assertIn("medical_supplies_total", sup_ov.get_json()["overview"])

        # Admin can create a new staff member; staff cannot
        new_staff_payload = {
            "name": "Sam Nurse",
            "email": "sam.nurse@tether.vet",
            "phone": "555-2211",
            "password": "StaffPassword123!",
            "role": "staff",
        }
        self.assertEqual(
            self.client.post("/api/dashboard/users", headers=staff_headers, json=new_staff_payload).status_code,
            403,
        )
        created_staff = self.client.post("/api/dashboard/users", headers=admin_headers, json=new_staff_payload)
        self.assertEqual(created_staff.status_code, 201)
        self.assertEqual(created_staff.get_json()["user"]["role"], "staff")

        # Medical Supplier adds a new medical supply item (staff cannot create supply directly)
        supply_payload = {
            "sku": "VAX-PARVO-50",
            "name": "Canine Parvovirus Vaccine (50-dose)",
            "category": "Vaccines",
            "unit_price": 85.0,
            "stock_quantity": 5,
            "reorder_level": 10,
            "expiry_date": "2027-12-31",
        }
        self.assertEqual(
            self.client.post("/api/dashboard/supplies", headers=staff_headers, json=supply_payload).status_code,
            403,
        )
        sup_res = self.client.post("/api/dashboard/supplies", headers=supplier_headers, json=supply_payload)
        self.assertEqual(sup_res.status_code, 201, sup_res.get_json())
        supply = sup_res.get_json()["supply"]
        self.assertEqual(supply["status"], "low_stock")

        # Staff places a restock order for 20 units -> Medical Supplier marks delivered -> stock auto-updates to 25 (in_stock)
        order_res = self.client.post(
            "/api/dashboard/supply-orders",
            headers=staff_headers,
            json={"supply_id": supply["id"], "quantity": 20, "notes": "Needed for clinic drive"},
        )
        self.assertEqual(order_res.status_code, 201, order_res.get_json())
        order = order_res.get_json()["order"]
        self.assertEqual(order["total_cost"], 1700.0)

        deliver = self.client.patch(
            f"/api/dashboard/supply-orders/{order['id']}",
            headers=supplier_headers,
            json={"status": "delivered"},
        )
        self.assertEqual(deliver.status_code, 200)
        self.assertEqual(deliver.get_json()["order"]["status"], "delivered")

        supplies_after = self.client.get("/api/dashboard/supplies?q=VAX-PARVO-50", headers=staff_headers).get_json()["supplies"]
        self.assertEqual(supplies_after[0]["stock_quantity"], 25)
        self.assertEqual(supplies_after[0]["status"], "in_stock")

    # --- Educational Resources ---

    def test_educational_resources(self) -> None:
        res = self.client.get("/api/resources?q=telemedicine")
        self.assertEqual(res.status_code, 200)
        self.assertGreaterEqual(res.get_json()["count"], 1)

        slug = res.get_json()["resources"][0]["slug"]
        article = self.client.get(f"/api/resources/{slug}")
        self.assertEqual(article.status_code, 200)
        self.assertIn("content", article.get_json()["resource"])

    # --- 24/7 Emergency Support ---

    def test_emergency_triage_flow(self) -> None:
        created = self.client.post(
            "/api/emergencies",
            json={
                "owner_name": "Jamie Fox",
                "owner_phone": "555-8811",
                "pet_name": "Buddy",
                "pet_species": "Dog",
                "severity": "critical",
                "symptoms": "Accidental dark chocolate ingestion and rapid breathing",
                "location": "Vet City - Downtown",
            },
        )
        self.assertEqual(created.status_code, 201, created.get_json())
        emg = created.get_json()["emergency"]
        self.assertTrue(emg["ticket_code"].startswith("EMG-"))
        self.assertIsNotNone(emg["assigned_vet_id"])

        # Staff can list and update emergency tickets
        staff_headers = self._staff_headers()
        upd = self.client.patch(
            f"/api/emergencies/{emg['id']}",
            headers=staff_headers,
            json={"status": "dispatched"},
        )
        self.assertEqual(upd.status_code, 200)
        self.assertEqual(upd.get_json()["emergency"]["status"], "dispatched")

    # --- Contact Form ---

    def test_contact_submission_and_staff_management(self) -> None:
        res = self.client.post(
            "/api/contact",
            json={
                "name": "Morgan Bell",
                "email": "morgan@example.com",
                "subject": "Home visit availability",
                "message": "Do your mobile vets cover the Westside neighborhood on weekends?",
            },
        )
        self.assertEqual(res.status_code, 201)
        msg_id = res.get_json()["submission"]["id"]

        _, owner_headers = self._register_and_headers("regular@example.com")
        self.assertEqual(self.client.get("/api/contact", headers=owner_headers).status_code, 403)

        staff_headers = self._staff_headers()
        resolved = self.client.patch(
            f"/api/contact/{msg_id}",
            headers=staff_headers,
            json={"status": "resolved"},
        )
        self.assertEqual(resolved.status_code, 200)
        self.assertEqual(resolved.get_json()["submission"]["status"], "resolved")

    # --- Customer Pet Medical Records Book & Admin Summarized View ---

    def test_customer_records_book_and_admin_summary(self) -> None:
        # Unauthenticated rejected
        self.assertEqual(self.client.get("/api/records").status_code, 401)

        # Demo registered customer sees their 3 seeded records
        demo_headers = self._login_headers("owner@tether.vet", "TetherOwner123!")
        demo_recs = self.client.get("/api/records", headers=demo_headers)
        self.assertEqual(demo_recs.status_code, 200)
        self.assertGreaterEqual(demo_recs.get_json()["count"], 3)

        # Download printable records book HTML
        book_dl = self.client.get("/api/records/book/download", headers=demo_headers)
        self.assertEqual(book_dl.status_code, 200)
        self.assertIn("Tether-Medical-Records-Book.html", book_dl.headers["Content-Disposition"])
        self.assertIn("Otitis Externa", book_dl.get_data(as_text=True))

        # Another customer is isolated from demo owner's records
        other_user, other_headers = self._register_and_headers("records.other@example.com")
        self.assertEqual(self.client.get("/api/records", headers=other_headers).get_json()["count"], 0)
        self.assertEqual(self.client.get("/api/records/MED-202601", headers=other_headers).status_code, 403)

        # Staff logs a new clinical intervention for the new customer
        staff_headers = self._staff_headers()
        admin_headers = self._admin_headers()
        created = self.client.post(
            "/api/records",
            headers=staff_headers,
            json={
                "owner_id": other_user["id"],
                "vet_id": 1,
                "pet_name": "Coco",
                "pet_species": "Dog",
                "pet_age_at_visit": "14 months",
                "ailment": "Mild Gastroenteritis",
                "intervention": "Subcutaneous fluids, anti-emetic injection, bland diet plan for 5 days.",
                "vaccines_given": "Leptospirosis Booster",
                "next_vaccine_date": "2027-03-10",
                "next_vaccine_notes": "Annual Core & Leptospirosis",
                "visit_datetime": "2026-12-10T11:20:00",
            },
        )
        self.assertEqual(created.status_code, 201, created.get_json())
        rec = created.get_json()["record"]
        self.assertTrue(rec["record_code"].startswith("MED-"))
        self.assertEqual(rec["doctor_name"], "Dr. Amina Okafor")

        # Customer now sees the record in their personal records book
        other_list = self.client.get("/api/records", headers=other_headers).get_json()
        self.assertEqual(other_list["count"], 1)
        self.assertEqual(other_list["records"][0]["ailment"], "Mild Gastroenteritis")

        # Admin summarized records view works for Admin & Staff, forbidden for pet_owner & supplier
        self.assertEqual(self.client.get("/api/dashboard/records-summary", headers=other_headers).status_code, 403)
        self.assertEqual(
            self.client.get("/api/dashboard/records-summary", headers=self._supplier_headers()).status_code,
            403,
        )

        summary_res = self.client.get("/api/dashboard/records-summary", headers=admin_headers)
        self.assertEqual(summary_res.status_code, 200, summary_res.get_json())
        body = summary_res.get_json()
        self.assertGreaterEqual(body["summary"]["total_records"], 4)
        self.assertGreaterEqual(body["summary"]["unique_pets_treated"], 3)
        self.assertTrue(len(body["top_ailments"]) >= 1)
        self.assertTrue(len(body["doctors_summary"]) >= 1)
        pet_names = {p["pet_name"] for p in body["pet_summaries"]}
        self.assertIn("Coco", pet_names)
        self.assertIn("Bella", pet_names)

    # --- Strict Email, Phone & Strong Password Validation Across All Endpoints ---

    def test_strict_email_phone_and_password_validation(self) -> None:
        # 1. Weak passwords rejected on registration
        weak_passwords = ["short1!", "alllowercase1!", "ALLUPPERCASE1!", "NoDigitsHere!", "NoSpecial123", "Has Space1!"]
        for pw in weak_passwords:
            r = self.client.post(
                "/api/auth/register",
                json={"name": "Test User", "email": "pwtest@example.com", "phone": "+254 712 345 678", "password": pw},
            )
            self.assertEqual(r.status_code, 400, f"Expected 400 for weak password: {pw}")

        # 2. Invalid emails rejected on registration, login, and contact
        bad_emails = ["plainaddress", "user..dot@example.com", ".lead@example.com", "user@nodot"]
        for em in bad_emails:
            r = self.client.post(
                "/api/auth/register",
                json={"name": "Test User", "email": em, "password": "StrongPassword1!"},
            )
            self.assertEqual(r.status_code, 400, f"Expected 400 for bad email on register: {em}")
            r_contact = self.client.post(
                "/api/contact",
                json={"name": "Test User", "email": em, "subject": "Hi", "message": "Testing bad email"},
            )
            self.assertEqual(r_contact.status_code, 400, f"Expected 400 for bad email on contact: {em}")

        # 3. Invalid phone numbers rejected on register, appointments, emergencies, and admin user creation
        bad_phones = ["12345", "abc-def-ghij", "(123 456-7890", "+123456789012345678"]
        for ph in bad_phones:
            r_reg = self.client.post(
                "/api/auth/register",
                json={"name": "Test User", "email": "phonetest@example.com", "phone": ph, "password": "StrongPassword1!"},
            )
            self.assertEqual(r_reg.status_code, 400, f"Expected 400 for bad phone on register: {ph}")

            r_emg = self.client.post(
                "/api/emergencies",
                json={
                    "owner_name": "Test Owner",
                    "owner_phone": ph,
                    "pet_name": "Rex",
                    "pet_species": "Dog",
                    "severity": "urgent",
                    "symptoms": "Limping on front paw",
                    "location": "Downtown",
                },
            )
            self.assertEqual(r_emg.status_code, 400, f"Expected 400 for bad phone on emergency: {ph}")

        # 4. Valid international phone & strong password succeed
        _, headers = self._register_and_headers("valid.user+pet@sub.example.com", password="ValidPassword1!")
        bad_appt = self.client.post(
            "/api/appointments",
            headers=headers,
            json={
                "vet_id": 1,
                "owner_phone": "not-a-phone",
                "pet_name": "Milo",
                "pet_species": "Dog",
                "service_type": "in_clinic",
                "scheduled_at": "2026-12-22T11:00:00",
                "reason": "Routine check",
            },
        )
        self.assertEqual(bad_appt.status_code, 400)

        good_appt = self.client.post(
            "/api/appointments",
            headers=headers,
            json={
                "vet_id": 1,
                "owner_phone": "+254 712 345 678",
                "pet_name": "Milo",
                "pet_species": "Dog",
                "service_type": "in_clinic",
                "scheduled_at": "2026-12-22T11:00:00",
                "reason": "Routine check",
            },
        )
        self.assertEqual(good_appt.status_code, 201, good_appt.get_json())

        # 5. Admin user creation also rejects weak passwords and bad phones
        admin_headers = self._admin_headers()
        weak_admin_create = self.client.post(
            "/api/dashboard/users",
            headers=admin_headers,
            json={"name": "Bad Staff", "email": "badstaff@tether.vet", "phone": "123", "role": "staff", "password": "weak"},
        )
        self.assertEqual(weak_admin_create.status_code, 400)

    # --- Pet Breeds Catalog API & Breed Persistence ---

    def test_breeds_catalog_and_breed_storage(self) -> None:
        res = self.client.get("/api/breeds")
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        for sp in ("Dog", "Cat", "Bird", "Rabbit", "Reptile", "Other"):
            self.assertIn(sp, body["breeds"])
            self.assertGreaterEqual(len(body["breeds"][sp]), 20)

        dog_res = self.client.get("/api/breeds?species=Dog")
        self.assertEqual(dog_res.status_code, 200)
        self.assertIn("Golden Retriever", dog_res.get_json()["breeds"])
        self.assertIn("Boerboel", dog_res.get_json()["breeds"])

        cat_res = self.client.get("/api/breeds?species=Cat")
        self.assertEqual(cat_res.status_code, 200)
        self.assertIn("Maine Coon", cat_res.get_json()["breeds"])

        self.assertEqual(self.client.get("/api/breeds?species=Dragon").status_code, 404)

        # Booking stores pet_breed
        _, headers = self._register_and_headers("breed.owner@example.com")
        appt = self.client.post(
            "/api/appointments",
            headers=headers,
            json={
                "vet_id": 1,
                "owner_phone": "+254 712 345 678",
                "pet_name": "Simba",
                "pet_species": "Dog",
                "pet_breed": "Rhodesian Ridgeback",
                "service_type": "in_clinic",
                "scheduled_at": "2026-12-23T09:30:00",
                "reason": "Annual checkup",
            },
        )
        self.assertEqual(appt.status_code, 201, appt.get_json())
        self.assertEqual(appt.get_json()["appointment"]["pet_breed"], "Rhodesian Ridgeback")

    # --- Multi-Pet Booking & Cross-Account Family Pet Record Sharing ---

    def test_multi_pet_booking_and_cross_account_record_sync(self) -> None:
        dad, dad_headers = self._register_and_headers("dad@family.com", name="Dad Carter")
        mom, mom_headers = self._register_and_headers("mom@family.com", name="Mom Carter")
        staff_headers = self._staff_headers()

        # Dad adds 3 family pets under one account (Dad's, Mom's, Child's)
        p1 = self.client.post(
            "/api/pets",
            headers=dad_headers,
            json={"name": "Rex", "species": "Dog", "breed": "German Shepherd Dog", "caretaker_label": "Dad's Pet"},
        ).get_json()["pet"]
        p2 = self.client.post(
            "/api/pets",
            headers=dad_headers,
            json={"name": "Luna", "species": "Cat", "breed": "Persian", "caretaker_label": "Mom's Pet"},
        ).get_json()["pet"]
        p3 = self.client.post(
            "/api/pets",
            headers=dad_headers,
            json={"name": "Tweety", "species": "Bird", "breed": "Budgerigar (Parakeet)", "caretaker_label": "Child's Pet"},
        ).get_json()["pet"]
        self.assertTrue(p1["pet_code"].startswith("PET-"))

        # 1. Book all 3 pets in ONE appointment (vet #1 fee = $55 * 3 = $165 + $15 booking fee = $180)
        multi = self.client.post(
            "/api/appointments",
            headers=dad_headers,
            json={
                "vet_id": 1,
                "pet_ids": [p1["id"], p2["id"], p3["id"]],
                "owner_phone": "+254 712 345 678",
                "service_type": "in_clinic",
                "scheduled_at": "2026-12-26T10:00:00",
                "reason": "Annual family pet wellness check",
            },
        )
        self.assertEqual(multi.status_code, 201, multi.get_json())
        appt = multi.get_json()["appointment"]
        self.assertEqual(appt["pets_count"], 3)
        self.assertEqual(appt["consultation_fee"], 165.0)
        self.assertEqual(appt["booking_fee"], 15.0)
        self.assertEqual(appt["total_amount"], 180.0)
        self.assertIn("Rex", appt["pets_summary"])
        self.assertIn("Luna", appt["pets_summary"])
        self.assertIn("Tweety", appt["pets_summary"])

        # 2. Staff logs a medical intervention on Dad's account for Rex
        rec1 = self.client.post(
            "/api/records",
            headers=staff_headers,
            json={
                "owner_id": dad["id"],
                "pet_id": p1["id"],
                "vet_id": 1,
                "pet_age_at_visit": "4 years",
                "ailment": "Annual Rabies & Deworming",
                "intervention": "Administered rabies vaccine and broad-spectrum dewormer.",
                "vaccines_given": "Rabies 1-Year",
                "next_vaccine_date": "2027-12-12",
                "visit_datetime": "2026-12-11T09:00:00",
            },
        )
        self.assertEqual(rec1.status_code, 201, rec1.get_json())

        # Before linking, Mom cannot see Dad's Rex records
        self.assertEqual(self.client.get("/api/records", headers=mom_headers).get_json()["count"], 0)

        # 3. Mom links Rex using Dad's email + pet name (or pet_code) -> records sync into BOTH accounts!
        linked = self.client.post(
            "/api/pets/link",
            headers=mom_headers,
            json={"owner_email": "dad@family.com", "pet_name": "Rex", "relationship_label": "Mom"},
        )
        self.assertEqual(linked.status_code, 200, linked.get_json())
        self.assertTrue(linked.get_json()["pet"]["is_shared"])

        # Mom now sees Rex in her pets AND sees Dad's past medical record for Rex in her Records Book!
        mom_pets = self.client.get("/api/pets", headers=mom_headers).get_json()["pets"]
        self.assertEqual(len(mom_pets), 1)
        self.assertEqual(mom_pets[0]["name"], "Rex")

        mom_recs = self.client.get("/api/records", headers=mom_headers).get_json()
        self.assertEqual(mom_recs["count"], 1)
        self.assertEqual(mom_recs["records"][0]["ailment"], "Annual Rabies & Deworming")

        # 4. Staff logs a NEW record when Mom brings Rex in -> BOTH Mom AND Dad see BOTH records!
        rec2 = self.client.post(
            "/api/records",
            headers=staff_headers,
            json={
                "owner_id": mom["id"],
                "pet_id": p1["id"],
                "vet_id": 3,
                "pet_age_at_visit": "4 years",
                "ailment": "Minor Paw Cut",
                "intervention": "Cleaned paw pad with antiseptic and applied protective bandage.",
                "visit_datetime": "2026-12-12T15:00:00",
            },
        )
        self.assertEqual(rec2.status_code, 201, rec2.get_json())

        dad_recs = self.client.get("/api/records", headers=dad_headers).get_json()
        mom_recs_after = self.client.get("/api/records", headers=mom_headers).get_json()
        self.assertEqual(dad_recs["count"], 2)
        self.assertEqual(mom_recs_after["count"], 2)

        # 5. Mom unlinking Rex does NOT delete Rex from Dad's account
        unlink = self.client.delete(f"/api/pets/{p1['id']}", headers=mom_headers)
        self.assertEqual(unlink.status_code, 200)
        self.assertEqual(len(self.client.get("/api/pets", headers=mom_headers).get_json()["pets"]), 0)
        self.assertEqual(len(self.client.get("/api/pets", headers=dad_headers).get_json()["pets"]), 3)


if __name__ == "__main__":
    unittest.main()
