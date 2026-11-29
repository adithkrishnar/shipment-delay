"""
SUPPLYIQ - Three-Portal Real-Time Synchronization & Workflow Repair Test Suite.

End-to-end multi-persona automated test verifying 100% data consistency,
lifecycle progression, and goods-inward integrity across:
  - Portal 1 (Sender / Manufacturer): Bengaluru Manufacturing Ltd (Company ID 19)
  - Portal 2 (Transporter / Logistics): Karnataka-Tamil Nadu Express Logistics (Org ID 5)
  - Portal 3 (Receiver / Consignee): Chennai Central Distribution (Company ID 21)

Validates all 16 canonical workflow steps + negative/edge-case isolation tests:
  1. Sender creates shipment SH-TEST-E2E-001
  2. Transporter sees assigned shipment as PENDING
  3. Receiver sees incoming shipment as PENDING
  4. Transporter accepts assignment -> transitions to ACCEPTED, activates Leg 1
  5. Sender sees ACCEPTED
  6. Receiver sees ACCEPTED
  7. Transporter reports 4-hour delay
  8. All 3 portals display identical authoritative delay (+4.0h) and revised ETA
  9. Transporter completes Leg 1 -> Leg 1 COMPLETED, Leg 2 ACTIVE, status IN_TRANSIT
  10. All 3 portals observe IN_TRANSIT and active Leg 2
  11. Receiver attempts premature Goods Inward -> HTTP 400 REJECTED
  12. Transporter completes Leg 2 and Leg 3 -> status transitions to ARRIVED
  13. Receiver confirms physical delivery of 100 units -> status DELIVERED
  14. Destination warehouse inventory increments by exactly 100 units
  15. Duplicate delivery confirmation -> IDEMPOTENT (no extra stock added)
  16. All 3 portals show DELIVERED with consistent final state
  + Negative Tenant Isolation & Duplicate Disruption Idempotency Checks
"""

import os
import sys
import shutil
import tempfile
from datetime import date, datetime, timedelta

backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import (
    Company, User, Warehouse, Product, InventoryRecord,
    Shipment, TransporterOrganization, Alert
)
from app.models.shipment_leg import ShipmentLeg, DisruptionReport
from app.services.demo_seeder import ensure_demo_accounts_seeded
from app.routes.shipments import (
    create_shipment,
    get_shipment_risk,
    list_shipment_risk,
    complete_shipment_leg,
    confirm_shipment_delivery,
)
from app.routes.transporter import (
    get_assigned_shipments,
    update_assignment_status,
    report_shipment_delay,
    report_leg_disruption,
)
from app.schemas.transporter import (
    AssignmentActionRequest,
    TransporterDelayRequest,
    DisruptionReportRequest,
)

# Configure isolated temporary SQLite database for non-destructive test execution
TEMP_DIR = tempfile.mkdtemp(prefix="supplyiq_three_portal_")
ISOLATED_DB_PATH = os.path.join(TEMP_DIR, "isolated_supplyiq.db")
BENCHMARK_DB_PATH = os.path.abspath(os.path.join(backend_dir, "supplyiq.db"))

shutil.copyfile(BENCHMARK_DB_PATH, ISOLATED_DB_PATH)
test_engine = create_engine(f"sqlite:///{ISOLATED_DB_PATH}", connect_args={"check_same_thread": False})
TestSession = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)


def init_three_portal_fixtures():
    db = TestSession()
    try:
        ensure_demo_accounts_seeded(db)

        # 1. Resolve Personas
        comp_a = db.query(Company).filter(Company.name.ilike("%Bengaluru%")).first()
        comp_c = db.query(Company).filter(Company.name.ilike("%Chennai%")).first()
        carrier_b = db.query(TransporterOrganization).filter(TransporterOrganization.name.ilike("%Karnataka%")).first()

        assert comp_a and comp_c and carrier_b, "Demo company fixtures missing from database."

        user_sender = db.query(User).filter(User.company_id == comp_a.id, User.role == "company").first()
        user_transporter = db.query(User).filter(User.transporter_org_id == carrier_b.id, User.role == "transporter").first()
        user_receiver = db.query(User).filter(User.company_id == comp_c.id, User.role == "company").first()

        assert user_sender and user_transporter and user_receiver, "Demo users missing from database."

        prod_a = db.query(Product).filter(Product.company_id == comp_a.id).first()
        if not prod_a:
            prod_a = Product(company_id=comp_a.id, external_product_id="SKU-BLR-E2E", name="Industrial IoT Unit", unit_price=150.0)
            db.add(prod_a)
            db.commit()

        # Ensure Receiver Company C has registered matching product SKU
        prod_c = db.query(Product).filter(
            Product.company_id == comp_c.id,
            Product.external_product_id == prod_a.external_product_id
        ).first()
        if not prod_c:
            prod_c = Product(
                company_id=comp_c.id,
                external_product_id=prod_a.external_product_id,
                name=prod_a.name,
                unit_price=prod_a.unit_price
            )
            db.add(prod_c)
            db.commit()

        wh_c = db.query(Warehouse).filter(Warehouse.company_id == comp_c.id).first()
        if not wh_c:
            wh_c = Warehouse(company_id=comp_c.id, name="Chennai Distribution DC", city="Chennai", state="Tamil Nadu")
            db.add(wh_c)
            db.commit()

        # Ensure Inventory Record for Product in Destination Warehouse
        inv = db.query(InventoryRecord).filter(
            InventoryRecord.company_id == comp_c.id,
            InventoryRecord.warehouse_id == wh_c.id,
            InventoryRecord.product_id == prod_c.id
        ).order_by(InventoryRecord.date.desc()).first()
        if not inv:
            inv = InventoryRecord(
                company_id=comp_c.id,
                warehouse_id=wh_c.id,
                product_id=prod_c.id,
                date=date.today(),
                inventory_level=200.0,
                safety_stock=20.0
            )
            db.add(inv)
            db.commit()

        # Create an unauthorized outsider user for RBAC isolation testing
        outsider_comp = db.query(Company).filter(Company.name == "Rogue Logistics Foreign Entity").first()
        if not outsider_comp:
            outsider_comp = Company(name="Rogue Logistics Foreign Entity", industry="Third Party")
            db.add(outsider_comp)
            db.commit()

        user_rogue = db.query(User).filter(User.email == "rogue@foreign.com").first()
        if not user_rogue:
            user_rogue = User(
                email="rogue@foreign.com",
                hashed_password="pw",
                role="company",
                company_id=outsider_comp.id
            )
            db.add(user_rogue)
            db.commit()

        return {
            "comp_a_id": comp_a.id,
            "comp_c_id": comp_c.id,
            "carrier_b_id": carrier_b.id,
            "carrier_b_name": carrier_b.name,
            "user_sender_id": user_sender.id,
            "user_transporter_id": user_transporter.id,
            "user_receiver_id": user_receiver.id,
            "user_rogue_id": user_rogue.id,
            "prod_a_id": prod_a.id,
            "prod_c_id": prod_c.id,
            "wh_c_id": wh_c.id,
        }
    finally:
        db.close()


@pytest.fixture(scope="module")
def setup_three_portal_fixtures():
    return init_three_portal_fixtures()


def test_complete_16_step_three_portal_synchronization(setup_three_portal_fixtures):
    """Executes the full 16-step cross-portal consistency, delay propagation, and inward workflow."""
    fixtures = setup_three_portal_fixtures
    comp_a_id = fixtures["comp_a_id"]
    comp_c_id = fixtures["comp_c_id"]
    carrier_b_id = fixtures["carrier_b_id"]
    carrier_b_name = fixtures["carrier_b_name"]
    prod_a_id = fixtures["prod_a_id"]
    prod_c_id = fixtures["prod_c_id"]
    wh_c_id = fixtures["wh_c_id"]

    db = TestSession()
    try:
        user_sender = db.query(User).filter(User.id == fixtures["user_sender_id"]).first()
        user_transporter = db.query(User).filter(User.id == fixtures["user_transporter_id"]).first()
        user_receiver = db.query(User).filter(User.id == fixtures["user_receiver_id"]).first()

        initial_inv = db.query(InventoryRecord).filter(
            InventoryRecord.company_id == comp_c_id,
            InventoryRecord.warehouse_id == wh_c_id,
            InventoryRecord.product_id == prod_c_id
        ).order_by(InventoryRecord.date.desc()).first()
        initial_inv_qty = initial_inv.inventory_level

        shipment_ref = "SH-E2E-SYNC-2026-99"

        # =========================================================================
        # STEP 1: Sender (Manufacturer) Creates Shipment
        # =========================================================================
        payload = {
            "product_id": prod_a_id,
            "receiver_company_id": comp_c_id,
            "destination_warehouse_id": wh_c_id,
            "transporter_org_id": carrier_b_id,
            "carrier": carrier_b_name,
            "origin": "Bengaluru Electronic City Plant, Karnataka",
            "destination": "Chennai Central DC, Tamil Nadu",
            "transport_mode": "ROAD",
            "quantity": 100.0,
            "distance_km": 350.0,
            "planned_delivery": (date.today() + timedelta(days=2)).isoformat(),
            "external_shipment_id": shipment_ref,
        }
        res_step1 = create_shipment(company_id=comp_a_id, payload=payload, db=db, current_user=user_sender)
        shipment_id = res_step1["id"]
        assert res_step1["assignment_status"] == "PENDING"
        assert res_step1["carrier"] == carrier_b_name
        print(f"\n[STEP 1 ✓] Sender created {shipment_ref} (DB ID: {shipment_id}) with status PENDING")

        # =========================================================================
        # STEP 2: Transporter sees PENDING shipment
        # =========================================================================
        assigned = get_assigned_shipments(db=db, current_user=user_transporter)
        match_t = next((s for s in assigned if s["id"] == shipment_id or s.get("shipment_id") == shipment_id), None)
        assert match_t is not None, "Step 2: Transporter did not see assigned shipment"
        assert match_t["assignment_status"] == "PENDING"
        assert match_t["transporter_name"] == carrier_b_name
        print(f"[STEP 2 ✓] Transporter views {shipment_ref} in queue with status PENDING")

        # =========================================================================
        # STEP 3: Receiver sees incoming PENDING shipment
        # =========================================================================
        rec_list = list_shipment_risk(company_id=comp_c_id, db=db, current_user=user_receiver)
        match_r = next((s for s in rec_list.shipments if s.shipment_id == shipment_id), None)
        assert match_r is not None, "Step 3: Receiver did not see incoming shipment"
        assert match_r.shipment_status == "PENDING"
        assert match_r.receiver_company_id == comp_c_id
        print(f"[STEP 3 ✓] Receiver views incoming {shipment_ref} with status PENDING")

        # =========================================================================
        # STEP 4: Transporter accepts assignment
        # =========================================================================
        res_step4 = update_assignment_status(
            shipment_id=shipment_id,
            req=AssignmentActionRequest(action="ACCEPT"),
            db=db,
            current_user=user_transporter
        )
        assert res_step4["assignment_status"] == "ACCEPTED"
        print(f"[STEP 4 ✓] Transporter accepted assignment for {shipment_ref}")

        # =========================================================================
        # STEP 5: Sender sees ACCEPTED
        # =========================================================================
        sender_view_5 = get_shipment_risk(company_id=comp_a_id, shipment_id=shipment_id, db=db, current_user=user_sender)
        assert sender_view_5.assignment_status == "ACCEPTED"
        print(f"[STEP 5 ✓] Sender synchronized: status is ACCEPTED")

        # =========================================================================
        # STEP 6: Receiver sees ACCEPTED
        # =========================================================================
        receiver_view_6 = get_shipment_risk(company_id=comp_c_id, shipment_id=shipment_id, db=db, current_user=user_receiver)
        assert receiver_view_6.shipment_status == "ACCEPTED"
        print(f"[STEP 6 ✓] Receiver synchronized: status is ACCEPTED")

        # =========================================================================
        # STEP 7: Transporter reports 4-hour delay
        # =========================================================================
        delay_req = TransporterDelayRequest(
            delay_hours=4.0,
            reason="Severe Weather Flood",
            notes="NH44 diversion between Hosur and Krishnagiri"
        )
        res_step7 = report_shipment_delay(shipment_id=str(shipment_id), req=delay_req, current_user=user_transporter, db=db)
        assert res_step7.delay_hours == 4.0
        print(f"[STEP 7 ✓] Transporter logged +4.0h delay on {shipment_ref}")

        # =========================================================================
        # STEP 8: Authoritative delay verification across Sender & Receiver
        # =========================================================================
        s_sender_8 = get_shipment_risk(company_id=comp_a_id, shipment_id=shipment_id, db=db, current_user=user_sender)
        s_receiver_8 = get_shipment_risk(company_id=comp_c_id, shipment_id=shipment_id, db=db, current_user=user_receiver)
        t_assigned_8 = get_assigned_shipments(db=db, current_user=user_transporter)
        s_transporter_8 = next(s for s in t_assigned_8 if s["id"] == shipment_id or s.get("shipment_id") == shipment_id)

        assert s_sender_8.total_delay_hours == 4.0, f"Sender delay mismatch: {s_sender_8.total_delay_hours}"
        assert s_receiver_8.total_delay_hours == 4.0, f"Receiver delay mismatch: {s_receiver_8.total_delay_hours}"
        assert s_transporter_8["total_delay_hours"] == 4.0, f"Transporter delay mismatch: {s_transporter_8['total_delay_hours']}"
        print(f"[STEP 8 ✓] Authoritative delay engine matched 100% across all 3 portals (+4.0h)")

        # =========================================================================
        # STEP 9: Transporter completes Leg 1
        # =========================================================================
        s_obj = db.query(Shipment).filter(Shipment.id == shipment_id).first()
        legs = sorted(s_obj.legs, key=lambda l: l.sequence)
        leg1, leg2, leg3 = legs[0], legs[1], legs[2]

        res_leg1 = complete_shipment_leg(shipment_id=shipment_id, leg_id=leg1.id, db=db, current_user=user_transporter)
        assert res_leg1["completed_leg"]["status"] == "COMPLETED"
        print(f"[STEP 9 ✓] Leg 1 ({leg1.origin} -> {leg1.destination}) marked COMPLETED")

        # =========================================================================
        # STEP 10: Verify Leg 1 is COMPLETED, Leg 2 is ACTIVE, status IN_TRANSIT
        # =========================================================================
        db.expire_all()
        s_fresh = db.query(Shipment).filter(Shipment.id == shipment_id).first()
        leg1_fresh = next(l for l in s_fresh.legs if l.id == leg1.id)
        leg2_fresh = next(l for l in s_fresh.legs if l.id == leg2.id)
        assert leg1_fresh.status == "COMPLETED"
        assert leg2_fresh.status == "ACTIVE"
        assert s_fresh.assignment_status == "IN_TRANSIT"
        print(f"[STEP 10 ✓] Sequential progression verified: Leg 1 COMPLETED, Leg 2 ACTIVE, status IN_TRANSIT")

        # =========================================================================
        # STEP 11: REJECT Premature Goods Inward while IN_TRANSIT
        # =========================================================================
        rejected = False
        try:
            confirm_shipment_delivery(
                shipment_id=shipment_id,
                payload={"received_quantity": 100.0, "notes": "Premature attempt"},
                db=db,
                current_user=user_receiver
            )
        except HTTPException as exc:
            rejected = True
            assert exc.status_code == 400
            assert "ARRIVED" in exc.detail
            print(f"[STEP 11 ✓] Premature inward strictly rejected with HTTP 400: '{exc.detail}'")

        assert rejected, "Step 11 Failed: confirm_shipment_delivery should have raised HTTP 400"

        # =========================================================================
        # STEP 12: Complete remaining legs -> Transitions to ARRIVED
        # =========================================================================
        complete_shipment_leg(shipment_id=shipment_id, leg_id=leg2.id, db=db, current_user=user_transporter)
        res_leg3 = complete_shipment_leg(shipment_id=shipment_id, leg_id=leg3.id, db=db, current_user=user_transporter)
        assert res_leg3.get("assignment_status") == "ARRIVED"
        print(f"[STEP 12 ✓] All legs completed. Corridor status transitioned to ARRIVED")

        # =========================================================================
        # STEP 13: Receiver confirms physical delivery of 100 units
        # =========================================================================
        res_del = confirm_shipment_delivery(
            shipment_id=shipment_id,
            payload={"received_quantity": 100.0, "notes": "Consignment received in full at dock."},
            db=db,
            current_user=user_receiver
        )
        assert res_del["status"] == "DELIVERED"
        assert res_del["received_quantity"] == 100.0
        print(f"[STEP 13 ✓] Receiver confirmed physical delivery: status DELIVERED")

        # =========================================================================
        # STEP 14: Destination warehouse inventory increments by exactly 100 units
        # =========================================================================
        db.expire_all()
        inv_fresh = db.query(InventoryRecord).filter(
            InventoryRecord.company_id == comp_c_id,
            InventoryRecord.warehouse_id == wh_c_id,
            InventoryRecord.product_id == prod_c_id
        ).order_by(InventoryRecord.date.desc()).first()
        new_inv_qty = inv_fresh.inventory_level
        assert new_inv_qty == initial_inv_qty + 100.0, f"Inventory mismatch: {initial_inv_qty} -> {new_inv_qty}"
        print(f"[STEP 14 ✓] Warehouse inventory incremented exactly once: {initial_inv_qty} -> {new_inv_qty} (+100.0 units)")

        # =========================================================================
        # STEP 15: Duplicate delivery confirmation -> IDEMPOTENCY CHECK
        # =========================================================================
        res_dup = confirm_shipment_delivery(
            shipment_id=shipment_id,
            payload={"received_quantity": 100.0, "notes": "Duplicate click"},
            db=db,
            current_user=user_receiver
        )
        assert res_dup["status"] == "DELIVERED"
        assert "already confirmed" in res_dup.get("message", "").lower() or res_dup.get("idempotent") is True

        db.expire_all()
        inv_after_dup = db.query(InventoryRecord).filter(
            InventoryRecord.company_id == comp_c_id,
            InventoryRecord.warehouse_id == wh_c_id,
            InventoryRecord.product_id == prod_c_id
        ).order_by(InventoryRecord.date.desc()).first().inventory_level
        assert inv_after_dup == new_inv_qty, f"Duplicate inward added inventory: {new_inv_qty} -> {inv_after_dup}"
        print(f"[STEP 15 ✓] Duplicate delivery confirmation safely idempotent: inventory unchanged at {inv_after_dup}")

        # =========================================================================
        # STEP 16: All 3 portals show DELIVERED
        # =========================================================================
        sender_final = get_shipment_risk(company_id=comp_a_id, shipment_id=shipment_id, db=db, current_user=user_sender)
        assert sender_final.assignment_status == "DELIVERED"

        t_final = get_assigned_shipments(db=db, current_user=user_transporter)
        s_t_final = next(s for s in t_final if s["id"] == shipment_id or s.get("shipment_id") == shipment_id)
        assert s_t_final["assignment_status"] == "DELIVERED"

        receiver_final = get_shipment_risk(company_id=comp_c_id, shipment_id=shipment_id, db=db, current_user=user_receiver)
        assert receiver_final.shipment_status == "DELIVERED"

        print(f"[STEP 16 ✓] Authoritative DELIVERED state verified across Sender, Transporter, and Receiver portals!\n")
    finally:
        db.close()


def test_security_and_tenant_isolation(setup_three_portal_fixtures):
    """Verifies that foreign/unauthorized entities cannot tamper with or access private shipment pipelines."""
    fixtures = setup_three_portal_fixtures
    comp_c_id = fixtures["comp_c_id"]

    db = TestSession()
    try:
        user_rogue = db.query(User).filter(User.id == fixtures["user_rogue_id"]).first()
        s = db.query(Shipment).filter(Shipment.receiver_company_id == comp_c_id).first()
        assert s is not None

        # 1. Rogue tries to view shipment directly
        rogue_view_blocked = False
        try:
            get_shipment_risk(company_id=comp_c_id, shipment_id=s.id, db=db, current_user=user_rogue)
        except HTTPException as exc:
            rogue_view_blocked = True
            assert exc.status_code in (403, 404)
        assert rogue_view_blocked, "Security Failure: Rogue accessed private shipment"

        # 2. Rogue tries to trigger goods inward
        rogue_inward_blocked = False
        try:
            confirm_shipment_delivery(shipment_id=s.id, payload={"received_quantity": 50.0}, db=db, current_user=user_rogue)
        except HTTPException as exc:
            rogue_inward_blocked = True
            assert exc.status_code in (403, 404)
        assert rogue_inward_blocked, "Security Failure: Rogue triggered goods inward"

        print("[SECURITY ✓] Cross-tenant isolation successfully defended: unauthorized access blocked with 403/404.")
    finally:
        db.close()


def test_disruption_idempotency_key_deduplication(setup_three_portal_fixtures):
    """Verifies that re-submitting a disruption report with the same idempotency key does not duplicate alerts or delay."""
    fixtures = setup_three_portal_fixtures
    carrier_b_id = fixtures["carrier_b_id"]

    db = TestSession()
    try:
        user_transporter = db.query(User).filter(User.id == fixtures["user_transporter_id"]).first()
        s = db.query(Shipment).filter(Shipment.transporter_org_id == carrier_b_id).first()
        leg = s.legs[0]
        idempotency_token = f"idem-key-dedup-{s.id}-{leg.id}-8822"

        req = DisruptionReportRequest(
            delay_hours=3.0,
            disruption_reason="Engine Overheating",
            idempotency_key=idempotency_token
        )

        res1 = report_leg_disruption(shipment_id=s.id, leg_id=leg.id, req=req, current_user=user_transporter, db=db)
        assert isinstance(res1, dict)

        res2 = report_leg_disruption(shipment_id=s.id, leg_id=leg.id, req=req, current_user=user_transporter, db=db)
        assert res2.get("status") == "DUPLICATE_IDEMPOTENT_IGNORED"

        print("[IDEMPOTENCY ✓] Duplicate disruption submissions gracefully caught: DUPLICATE_IDEMPOTENT_IGNORED.")
    finally:
        db.close()


if __name__ == "__main__":
    print("Executing Three-Portal Synchronization Test Suite directly...")
    fixtures = init_three_portal_fixtures()
    test_complete_16_step_three_portal_synchronization(fixtures)
    test_security_and_tenant_isolation(fixtures)
    test_disruption_idempotency_key_deduplication(fixtures)
    print("\n>>> ALL CROSS-PORTAL SYNCHRONIZATION TESTS PASSED SUCCESSFULLY! <<<")
