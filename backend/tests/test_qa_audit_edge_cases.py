"""
QA Audit & Edge-Case Unit Tests.

Covers normal paths and failure/edge cases for:
- recommendation_engine.generate_recommendations (null disruption_reason, zero/critical delays)
- shipments.confirm_shipment_delivery (explicit 0 qty, negative qty, non-numeric qty, normal auto-provisioning)
- transporter.get_recent_disruptions fallback (delay_hours=0, transporter cross-tenant isolation)
"""
from datetime import date, datetime, timedelta

import pytest
from fastapi import HTTPException

from app.models import Company, InventoryRecord, Product, Shipment, TransporterOrganization, User, Warehouse
from app.models.shipment_delay import DelayReasonEnum, ShipmentDelay
from app.models.shipment_leg import DisruptionReport, ShipmentLeg
from app.routes.shipments import confirm_shipment_delivery
from app.routes.transporter import get_recent_disruptions
from app.services.recommendation_engine import generate_recommendations


def _make_company(db, name: str, is_demo: int = 0, currency: str = "INR") -> Company:
    c = Company(name=name, industry="Test", is_demo=is_demo, default_currency=currency)
    db.add(c)
    db.commit()
    db.refresh(c)
    return c


def test_recommendation_engine_handles_null_disruption_reason(db_session):
    """Ensure disruption_reason=None does not raise AttributeError."""
    comp = _make_company(db_session, "QA Recs Co")
    prod = Product(company_id=comp.id, external_product_id="SKU-QA-1", name="QA Widget", unit_price=100.0)
    db_session.add(prod)
    db_session.commit()

    shipment = Shipment(
        company_id=comp.id,
        product_id=prod.id,
        external_shipment_id="SH-QA-001",
        origin="Plant A",
        destination="DC B",
        planned_delivery=date.today() + timedelta(days=2),
        quantity=40.0,
        assignment_status="DELAYED",
    )
    db_session.add(shipment)
    db_session.commit()

    leg = ShipmentLeg(shipment_id=shipment.id, sequence=1, mode="ROAD", origin="Plant A", destination="DC B")
    db_session.add(leg)
    db_session.commit()

    db_session.add(
        DisruptionReport(
            shipment_id=shipment.id,
            leg_id=leg.id,
            delay_hours=18.0,
            disruption_reason="",
            unmet_demand_units=10.0,
            estimated_cost_loss=2000.0,
        )
    )
    db_session.commit()

    recs = generate_recommendations(db_session, comp.id)
    assert len(recs) >= 1
    assert recs[0]["priority"] == "CRITICAL"
    assert "transit disruption" in recs[0]["reason"].lower()


def test_recommendation_engine_low_delay_path(db_session):
    """Sub-12h delay with zero unmet demand produces LOW priority Monitor recommendation."""
    comp = _make_company(db_session, "QA Low Delay Co")
    prod = Product(company_id=comp.id, external_product_id="SKU-QA-2", name="QA Sensor", unit_price=50.0)
    db_session.add(prod)
    db_session.commit()

    shipment = Shipment(
        company_id=comp.id,
        product_id=prod.id,
        external_shipment_id="SH-QA-002",
        origin="Hub A",
        destination="Hub B",
        planned_delivery=date.today() + timedelta(days=2),
        quantity=20.0,
        assignment_status="DELAYED",
    )
    db_session.add(shipment)
    db_session.commit()

    leg = ShipmentLeg(shipment_id=shipment.id, sequence=1, mode="ROAD", origin="Hub A", destination="Hub B")
    db_session.add(leg)
    db_session.commit()

    db_session.add(
        DisruptionReport(
            shipment_id=shipment.id,
            leg_id=leg.id,
            delay_hours=4.0,
            disruption_reason="TRAFFIC_CONGESTION",
            unmet_demand_units=0.0,
            estimated_cost_loss=0.0,
        )
    )
    db_session.commit()

    recs = generate_recommendations(db_session, comp.id)
    disruption_recs = [r for r in recs if r["action_type"] == "DISRUPTION_MITIGATION"]
    assert len(disruption_recs) == 1
    assert disruption_recs[0]["priority"] == "LOW"
    assert "traffic congestion" in disruption_recs[0]["reason"].lower()


def _setup_arrived_shipment(db_session, sender_name: str, receiver_name: str, qty: float = 50.0):
    sender = _make_company(db_session, sender_name)
    receiver = _make_company(db_session, receiver_name)
    receiver_user = User(
        email=f"rcv-{receiver.id}@example.com",
        hashed_password="pw",
        role="company",
        company_id=receiver.id,
    )
    prod = Product(
        company_id=sender.id,
        external_product_id=f"SKU-SND-{sender.id}",
        name="QA Assembly",
        category="Hardware",
        unit_price=100.0,
        unit_cost=60.0,
    )
    db_session.add_all([receiver_user, prod])
    db_session.commit()

    shipment = Shipment(
        company_id=sender.id,
        receiver_company_id=receiver.id,
        product_id=prod.id,
        external_shipment_id=f"SH-RCV-{receiver.id}",
        origin="Sender Plant",
        destination="Receiver DC",
        planned_delivery=date.today(),
        quantity=qty,
        assignment_status="ARRIVED",
    )
    db_session.add(shipment)
    db_session.commit()
    return sender, receiver, receiver_user, prod, shipment


def test_confirm_delivery_explicit_zero_quantity_preserved(db_session):
    """Explicit received_quantity=0 must NOT silently fall back to 100.0."""
    _, receiver, receiver_user, _, shipment = _setup_arrived_shipment(db_session, "SndZero", "RcvZero", qty=75.0)
    res = confirm_shipment_delivery(
        shipment_id=shipment.id,
        payload={"received_quantity": 0},
        db=db_session,
        current_user=receiver_user,
    )
    assert res["received_quantity"] == 0.0
    assert res["new_inventory_level"] == 0.0
    assert db_session.query(Warehouse).filter(Warehouse.company_id == receiver.id).count() == 1
    assert db_session.query(InventoryRecord).filter(InventoryRecord.company_id == receiver.id).first().inventory_level == 0.0


def test_confirm_delivery_rejects_negative_and_non_numeric_quantity(db_session):
    """Negative or non-numeric received_quantity must fail with HTTP 400."""
    _, _, receiver_user, _, shipment = _setup_arrived_shipment(db_session, "SndBad", "RcvBad", qty=30.0)

    with pytest.raises(HTTPException) as exc_neg:
        confirm_shipment_delivery(
            shipment_id=shipment.id,
            payload={"received_quantity": -5},
            db=db_session,
            current_user=receiver_user,
        )
    assert exc_neg.value.status_code == 400

    with pytest.raises(HTTPException) as exc_str:
        confirm_shipment_delivery(
            shipment_id=shipment.id,
            payload={"received_quantity": "abc"},
            db=db_session,
            current_user=receiver_user,
        )
    assert exc_str.value.status_code == 400


def test_recent_disruptions_fallback_scopes_transporter_and_preserves_zero_delay(db_session):
    """
    Fallback ShipmentDelay query must:
    1. Not leak other orgs' delays to a transporter.
    2. Preserve delay_hours=0.0 instead of fabricating 4.0.
    """
    comp_a = _make_company(db_session, "Fallback Co A")
    comp_b = _make_company(db_session, "Fallback Co B")
    org_a = TransporterOrganization(name="Org A QA", code="ORG-A-QA")
    org_b = TransporterOrganization(name="Org B QA", code="ORG-B-QA")
    db_session.add_all([org_a, org_b])
    db_session.commit()

    user_a = User(email="ta@qa.com", hashed_password="pw", role="transporter", transporter_org_id=org_a.id, carrier_name=org_a.name)
    user_b = User(email="tb@qa.com", hashed_password="pw", role="transporter", transporter_org_id=org_b.id, carrier_name=org_b.name)
    db_session.add_all([user_a, user_b])
    db_session.commit()

    prod_a = Product(company_id=comp_a.id, external_product_id="SKU-FB-A", name="Prod A")
    prod_b = Product(company_id=comp_b.id, external_product_id="SKU-FB-B", name="Prod B")
    db_session.add_all([prod_a, prod_b])
    db_session.commit()

    shp_a = Shipment(company_id=comp_a.id, product_id=prod_a.id, transporter_org_id=org_a.id, external_shipment_id="SH-FB-A", origin="A", destination="B", planned_delivery=date.today(), carrier=org_a.name)
    shp_b = Shipment(company_id=comp_b.id, product_id=prod_b.id, transporter_org_id=org_b.id, external_shipment_id="SH-FB-B", origin="C", destination="D", planned_delivery=date.today(), carrier=org_b.name)
    db_session.add_all([shp_a, shp_b])
    db_session.commit()

    now = datetime.utcnow()
    db_session.add_all([
        ShipmentDelay(shipment_id=shp_a.id, transporter_org_id=org_a.id, reported_by_user_id=user_a.id, previous_eta=now, new_eta=now, delay_hours=0.0, reason=DelayReasonEnum.OTHER),
        ShipmentDelay(shipment_id=shp_b.id, transporter_org_id=org_b.id, reported_by_user_id=user_b.id, previous_eta=now, new_eta=now + timedelta(hours=6), delay_hours=6.0, reason=DelayReasonEnum.OTHER),
    ])
    db_session.commit()

    res_a = get_recent_disruptions(current_user=user_a, db=db_session)
    assert all(item["external_shipment_id"] != "SH-FB-B" for item in res_a)
    matching = [item for item in res_a if item["external_shipment_id"] == "SH-FB-A"]
    assert len(matching) == 1
    assert matching[0]["delay_hours"] == 0.0
