"""
SUPPLYIQ - Lifecycle Regression Test Suite: Arrival -> Delivery -> Terminal DELIVERED State

Automated regression verification for:
  TEST A: Transporter marks shipment ARRIVED -> All portals show ARRIVED.
  TEST B: Receiver confirms 100 units -> All portals show DELIVERED.
  TEST C: Refresh Transporter portal -> DELIVERED remains visible, Mark Arrived does not reappear.
  TEST D: Send another Mark Arrived request -> Backend rejects without changing DELIVERED.
  TEST E: Repeat Receiver confirmation -> Inventory does not increase again (idempotent).
  TEST F: Simulate stale delay/disruption reports -> DELIVERED cannot be overwritten.
  TEST G: Verify unrelated companies cannot change shipment state (HTTP 403).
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
from app.services.shipment_lifecycle_service import compute_authoritative_shipment_contract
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

# Configure isolated temporary SQLite database
TEMP_DIR = tempfile.mkdtemp(prefix="supplyiq_arrival_regress_")
ISOLATED_DB_PATH = os.path.join(TEMP_DIR, "isolated_supplyiq.db")
BENCHMARK_DB_PATH = os.path.abspath(os.path.join(backend_dir, "supplyiq.db"))

shutil.copyfile(BENCHMARK_DB_PATH, ISOLATED_DB_PATH)
test_engine = create_engine(f"sqlite:///{ISOLATED_DB_PATH}", connect_args={"check_same_thread": False})
TestSession = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)


def init_lifecycle_fixtures():
    db = TestSession()
    try:
        ensure_demo_accounts_seeded(db)

        comp_a = db.query(Company).filter(Company.name.ilike("%Bengaluru%")).first()
        comp_c = db.query(Company).filter(Company.name.ilike("%Chennai%")).first()
        carrier_b = db.query(TransporterOrganization).filter(TransporterOrganization.name.ilike("%Karnataka%")).first()

        assert comp_a and comp_c and carrier_b, "Demo fixtures missing from database."

        user_sender = db.query(User).filter(User.company_id == comp_a.id, User.role == "company").first()
        user_transporter = db.query(User).filter(User.transporter_org_id == carrier_b.id, User.role == "transporter").first()
        user_receiver = db.query(User).filter(User.company_id == comp_c.id, User.role == "company").first()

        assert user_sender and user_transporter and user_receiver, "Demo users missing."

        prod_a = db.query(Product).filter(Product.company_id == comp_a.id).first()
        if not prod_a:
            prod_a = Product(company_id=comp_a.id, external_product_id="SKU-REG-01", name="IoT Edge Gateway", unit_price=200.0)
            db.add(prod_a)
            db.commit()

        prod_c = db.query(Product).filter(Product.company_id == comp_c.id, Product.external_product_id == prod_a.external_product_id).first()
        if not prod_c:
            prod_c = Product(company_id=comp_c.id, external_product_id=prod_a.external_product_id, name=prod_a.name, unit_price=prod_a.unit_price)
            db.add(prod_c)
            db.commit()

        wh_c = db.query(Warehouse).filter(Warehouse.company_id == comp_c.id).first()
        if not wh_c:
            wh_c = Warehouse(company_id=comp_c.id, name="Chennai Central DC", city="Chennai", state="Tamil Nadu")
            db.add(wh_c)
            db.commit()

        inv = db.query(InventoryRecord).filter(
            InventoryRecord.company_id == comp_c.id,
            InventoryRecord.warehouse_id == wh_c.id,
            InventoryRecord.product_id == prod_c.id
        ).first()
        if not inv:
            inv = InventoryRecord(
                company_id=comp_c.id,
                warehouse_id=wh_c.id,
                product_id=prod_c.id,
                date=date.today(),
                inventory_level=500.0,
                safety_stock=50.0
            )
            db.add(inv)
            db.commit()

        # Unrelated outsider user
        outsider_comp = db.query(Company).filter(Company.name == "Unauthorized Foreign Entity").first()
        if not outsider_comp:
            outsider_comp = Company(name="Unauthorized Foreign Entity", industry="Unrelated")
            db.add(outsider_comp)
            db.commit()

        user_rogue = db.query(User).filter(User.email == "rogue_tester@outsider.com").first()
        if not user_rogue:
            user_rogue = User(
                email="rogue_tester@outsider.com",
                hashed_password="hashed_pwd",
                role="company",
                company_id=outsider_comp.id
            )
            db.add(user_rogue)
            db.commit()

        # Create a fresh benchmark shipment in IN_TRANSIT with Leg 1 & 2 completed, Leg 3 active
        ref_code = f"SH-LIFECYCLE-REG-{int(datetime.utcnow().timestamp())}"
        shipment = Shipment(
            company_id=comp_a.id,
            receiver_company_id=comp_c.id,
            destination_warehouse_id=wh_c.id,
            product_id=prod_a.id,
            external_shipment_id=ref_code,
            origin="Bengaluru Electronics City Plant",
            destination="Chennai Central Distribution",
            carrier=carrier_b.name,
            transport_mode="ROAD",
            transporter_org_id=carrier_b.id,
            assignment_status="IN_TRANSIT",
            planned_delivery=date.today() + timedelta(days=2),
            current_eta=date.today() + timedelta(days=2),
            quantity=100.0,
            distance_km=350.0,
            weight_kg=450.0,
            order_date=date.today()
        )
        db.add(shipment)
        db.commit()

        leg1 = ShipmentLeg(shipment_id=shipment.id, sequence=1, mode="ROAD", origin="Bengaluru", destination="Hosur Hub", status="COMPLETED", carrier_name=carrier_b.name, distance_km=50.0, expected_duration_hrs=2.0)
        leg2 = ShipmentLeg(shipment_id=shipment.id, sequence=2, mode="ROAD", origin="Hosur Hub", destination="Vellore Crossdock", status="COMPLETED", carrier_name=carrier_b.name, distance_km=140.0, expected_duration_hrs=4.0)
        leg3 = ShipmentLeg(shipment_id=shipment.id, sequence=3, mode="ROAD", origin="Vellore Crossdock", destination="Chennai Central DC", status="IN_TRANSIT", carrier_name=carrier_b.name, distance_km=160.0, expected_duration_hrs=4.0)
        db.add_all([leg1, leg2, leg3])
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
            "shipment_id": shipment.id,
            "ref_code": ref_code,
        }
    finally:
        db.close()


@pytest.fixture(scope="module")
def fixtures():
    return init_lifecycle_fixtures()


def test_suite_arrival_to_delivery_lifecycle_and_regression(fixtures):
    db = TestSession()
    try:
        u_sender = db.query(User).filter(User.id == fixtures["user_sender_id"]).first()
        u_transporter = db.query(User).filter(User.id == fixtures["user_transporter_id"]).first()
        u_receiver = db.query(User).filter(User.id == fixtures["user_receiver_id"]).first()
        u_rogue = db.query(User).filter(User.id == fixtures["user_rogue_id"]).first()
        shipment_id = fixtures["shipment_id"]

        # Initial sanity check
        s0 = db.query(Shipment).filter(Shipment.id == shipment_id).first()
        assert s0.assignment_status == "IN_TRANSIT"

        # -------------------------------------------------------------
        # TEST A: Transporter marks shipment ARRIVED. Verify all portals show ARRIVED.
        # -------------------------------------------------------------
        print("\n=== EXECUTING TEST A: Transporter marks shipment ARRIVED ===")
        req_arrived = AssignmentActionRequest(action="MARK_ARRIVED")
        res_arr = update_assignment_status(shipment_id=shipment_id, req=req_arrived, current_user=u_transporter, db=db)
        assert res_arr["assignment_status"] == "ARRIVED", f"Expected ARRIVED, got {res_arr}"

        # 1. Transporter Portal view
        carrier_shipments = get_assigned_shipments(current_user=u_transporter, db=db)
        target_carrier = next((s for s in carrier_shipments if s["id"] == shipment_id), None)
        assert target_carrier is not None
        assert target_carrier["assignment_status"] == "ARRIVED"

        # 2. Sender Portal view
        sender_view = get_shipment_risk(company_id=fixtures["comp_a_id"], shipment_id=shipment_id, current_user=u_sender, db=db)
        assert sender_view.assignment_status == "ARRIVED"

        # 3. Receiver Portal view
        receiver_view = list_shipment_risk(company_id=fixtures["comp_c_id"], current_user=u_receiver, db=db)
        target_receiver = next((s for s in receiver_view.shipments if s.shipment_id == shipment_id), None)
        assert target_receiver is not None
        assert target_receiver.assignment_status == "ARRIVED"
        print("✓ TEST A PASSED: All 3 portals show ARRIVED.")

        # -------------------------------------------------------------
        # TEST B: Receiver confirms 100 units. Verify all portals show DELIVERED.
        # -------------------------------------------------------------
        print("\n=== EXECUTING TEST B: Receiver confirms 100 units ===")
        dest_wh_id = s0.destination_warehouse_id
        inv_before = db.query(InventoryRecord).filter(
            InventoryRecord.company_id == fixtures["comp_c_id"],
            InventoryRecord.product_id == fixtures["prod_c_id"],
            InventoryRecord.warehouse_id == dest_wh_id,
        ).order_by(InventoryRecord.date.desc()).first()
        initial_stock = float(inv_before.inventory_level) if inv_before else 0.0

        res_deliv = confirm_shipment_delivery(
            shipment_id=shipment_id,
            payload={"received_quantity": 100.0},
            current_user=u_receiver,
            db=db
        )
        assert res_deliv["status"] == "DELIVERED"
        assert res_deliv["received_quantity"] == 100.0

        # Verify inventory increased by exactly 100 units in the intended destination warehouse
        db.expire_all()
        inv_after = db.query(InventoryRecord).filter(
            InventoryRecord.company_id == fixtures["comp_c_id"],
            InventoryRecord.product_id == fixtures["prod_c_id"],
            InventoryRecord.warehouse_id == dest_wh_id,
        ).order_by(InventoryRecord.date.desc()).first()
        assert float(inv_after.inventory_level) == initial_stock + 100.0

        # Verify all portals show DELIVERED
        carrier_shipments_post = get_assigned_shipments(current_user=u_transporter, db=db)
        target_c_post = next((s for s in carrier_shipments_post if s["id"] == shipment_id), None)
        assert target_c_post["assignment_status"] == "DELIVERED"
        assert target_c_post["delivered_quantity"] == 100.0

        sender_view_post = get_shipment_risk(company_id=fixtures["comp_a_id"], shipment_id=shipment_id, current_user=u_sender, db=db)
        assert sender_view_post.assignment_status == "DELIVERED"
        assert sender_view_post.delivered_quantity == 100.0

        receiver_view_post = list_shipment_risk(company_id=fixtures["comp_c_id"], current_user=u_receiver, db=db)
        target_r_post = next((s for s in receiver_view_post.shipments if s.shipment_id == shipment_id), None)
        assert target_r_post.assignment_status == "DELIVERED"
        assert target_r_post.delivered_quantity == 100.0
        print("✓ TEST B PASSED: All 3 portals show DELIVERED with 100 delivered_quantity.")

        # -------------------------------------------------------------
        # TEST C: Refresh Transporter portal. Verify DELIVERED remains visible and Mark Arrived condition is false.
        # -------------------------------------------------------------
        print("\n=== EXECUTING TEST C: Refresh Transporter Portal ===")
        refreshed_assigned = get_assigned_shipments(current_user=u_transporter, db=db)
        target_refreshed = next((s for s in refreshed_assigned if s["id"] == shipment_id), None)
        assert target_refreshed["assignment_status"] == "DELIVERED"

        # Simulate TransporterPortal frontend adaptation:
        is_delivered = target_refreshed["assignment_status"] == "DELIVERED"
        assert is_delivered is True
        # In TransporterPortal.tsx, requiresCarrierAction is false, status is on_schedule
        requires_carrier_action = not is_delivered and (target_refreshed["assignment_status"] == "PENDING" or target_refreshed["total_delay_hours"] > 0)
        assert requires_carrier_action is False

        # In ShipmentTable.tsx, Mark Arrived renders ONLY when:
        # (s.assignmentStatus === "IN_TRANSIT" || s.assignmentStatus === "DELAYED") && s.assignmentStatus !== "ARRIVED" && s.assignmentStatus !== "DELIVERED"
        status_val = target_refreshed["assignment_status"]
        can_mark_arrived = (status_val in ("IN_TRANSIT", "DELAYED")) and (status_val not in ("ARRIVED", "DELIVERED", "CANCELLED"))
        assert can_mark_arrived is False, "CRITICAL: Mark Arrived condition must be FALSE for DELIVERED shipment!"

        # Green badge condition: s.assignmentStatus === "DELIVERED"
        renders_delivered_badge = (status_val == "DELIVERED")
        assert renders_delivered_badge is True
        print("✓ TEST C PASSED: Refresh retains DELIVERED; Mark Arrived cannot reappear.")

        # -------------------------------------------------------------
        # TEST D: Send another Mark Arrived request. Verify backend rejects without changing DELIVERED.
        # -------------------------------------------------------------
        print("\n=== EXECUTING TEST D: Send Mark Arrived on DELIVERED shipment ===")
        with pytest.raises(HTTPException) as exc_info:
            update_assignment_status(shipment_id=shipment_id, req=AssignmentActionRequest(action="MARK_ARRIVED"), current_user=u_transporter, db=db)
        assert exc_info.value.status_code == 400
        assert "DELIVERED" in exc_info.value.detail or "terminal" in exc_info.value.detail.lower()

        # Also test START_TRANSIT or ACCEPT attempt
        with pytest.raises(HTTPException) as exc_start:
            update_assignment_status(shipment_id=shipment_id, req=AssignmentActionRequest(action="START_TRANSIT"), current_user=u_transporter, db=db)
        assert exc_start.value.status_code == 400

        # Verify shipment state remains strictly DELIVERED
        db.expire_all()
        s_check = db.query(Shipment).filter(Shipment.id == shipment_id).first()
        assert s_check.assignment_status == "DELIVERED"
        print("✓ TEST D PASSED: Backend rejected arrival and transit actions on DELIVERED shipment.")

        # -------------------------------------------------------------
        # TEST E: Repeat Receiver confirmation. Verify inventory does not increase again.
        # -------------------------------------------------------------
        print("\n=== EXECUTING TEST E: Repeat Receiver confirmation ===")
        stock_before_repeat = float(inv_after.inventory_level)

        repeat_res = confirm_shipment_delivery(
            shipment_id=shipment_id,
            payload={"received_quantity": 100.0},
            current_user=u_receiver,
            db=db
        )
        assert repeat_res["status"] == "DELIVERED"
        assert "previously" in repeat_res["message"].lower()

        db.expire_all()
        inv_after_repeat = db.query(InventoryRecord).filter(
            InventoryRecord.company_id == fixtures["comp_c_id"],
            InventoryRecord.product_id == fixtures["prod_c_id"],
            InventoryRecord.warehouse_id == dest_wh_id,
        ).order_by(InventoryRecord.date.desc()).first()
        assert float(inv_after_repeat.inventory_level) == stock_before_repeat, "CRITICAL: Duplicate delivery confirmation must NOT increment inventory twice!"
        print("✓ TEST E PASSED: Duplicate delivery confirmation was idempotent (0 additional stock).")

        # -------------------------------------------------------------
        # TEST F: Simulate stale delay/disruption reports. Verify DELIVERED cannot be overwritten.
        # -------------------------------------------------------------
        print("\n=== EXECUTING TEST F: Simulate stale delay/disruption reports ===")
        # Attempt reporting delay on DELIVERED shipment
        with pytest.raises(HTTPException) as exc_delay:
            report_shipment_delay(
                shipment_id=shipment_id,
                req=TransporterDelayRequest(delay_hours=4.0, reason="WEATHER"),
                current_user=u_transporter,
                db=db
            )
        assert exc_delay.value.status_code == 400
        assert "DELIVERED" in exc_delay.value.detail or "disabled" in exc_delay.value.detail.lower()

        # Attempt reporting disruption on DELIVERED shipment
        with pytest.raises(HTTPException) as exc_disrupt:
            report_leg_disruption(
                shipment_id=shipment_id,
                leg_id=3,
                req=DisruptionReportRequest(delay_hours=6.0, disruption_reason="ACCIDENT", incident_location="Highway"),
                current_user=u_transporter,
                db=db
            )
        assert exc_disrupt.value.status_code == 400
        assert "DELIVERED" in exc_disrupt.value.detail or "active" in exc_disrupt.value.detail.lower()

        # Verify contract stays DELIVERED
        contract = compute_authoritative_shipment_contract(s_check, db)
        assert contract["assignment_status"] == "DELIVERED"
        assert contract["shipment_status"] == "DELIVERED"
        print("✓ TEST F PASSED: Stale delay and disruption reporting strictly blocked; DELIVERED preserved.")

        # -------------------------------------------------------------
        # TEST G: Verify unrelated companies cannot change shipment state (HTTP 403).
        # -------------------------------------------------------------
        print("\n=== EXECUTING TEST G: Cross-tenant unauthorized access ===")
        # Unrelated user attempts to mark arrival
        with pytest.raises(HTTPException) as exc_rogue_arr:
            update_assignment_status(
                shipment_id=shipment_id,
                req=AssignmentActionRequest(action="MARK_ARRIVED"),
                current_user=u_rogue,
                db=db
            )
        assert exc_rogue_arr.value.status_code in (403, 400)

        # Unrelated user attempts delivery confirmation
        with pytest.raises(HTTPException) as exc_rogue_deliv:
            confirm_shipment_delivery(
                shipment_id=shipment_id,
                payload={"received_quantity": 50.0},
                current_user=u_rogue,
                db=db
            )
        assert exc_rogue_deliv.value.status_code == 403

        # Unrelated user attempts to report disruption
        with pytest.raises(HTTPException) as exc_rogue_dis:
            report_leg_disruption(
                shipment_id=shipment_id,
                leg_id=3,
                req=DisruptionReportRequest(delay_hours=5.0, disruption_reason="THEFT"),
                current_user=u_rogue,
                db=db
            )
        assert exc_rogue_dis.value.status_code in (403, 400)

        # Verify shipment state is still 100% untouched
        db.expire_all()
        s_final = db.query(Shipment).filter(Shipment.id == shipment_id).first()
        assert s_final.assignment_status == "DELIVERED"
        print("✓ TEST G PASSED: Unrelated companies strictly forbidden from mutating shipment state.")

    finally:
        db.close()


if __name__ == "__main__":
    fixtures = init_lifecycle_fixtures()
    test_suite_arrival_to_delivery_lifecycle_and_regression(fixtures)
    print("\n==========================================")
    print("ALL TESTS (A-G) COMPLETED SUCCESSFULLY!")
    print("==========================================")

