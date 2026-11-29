from datetime import datetime, date, timedelta
from typing import Optional, Dict, Any, List
from fastapi import HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy import or_, func

from app.models.shipment import Shipment
from app.models.shipment_leg import ShipmentLeg, DisruptionReport
from app.models.shipment_delay import ShipmentDelay
from app.models.company import Company
from app.models.warehouse import Warehouse
from app.models.product import Product
from app.models.inventory import InventoryRecord
from app.models.alert import Alert
from app.models.user import User


def get_authoritative_delay_hours(shipment: Shipment, db: Session) -> float:
    """
    Computes single authoritative shipment-level delay in hours.
    Sources in order of authority:
    1. Latest recorded ShipmentDelay entry for this shipment.
    2. Sum of leg delays if legs exist and have recorded delays.
    3. Planned vs Current ETA difference if current_eta > planned_delivery.
    4. 0.0 if on schedule or delivered on time.
    """
    if shipment.assignment_status == "DELIVERED" and shipment.actual_delivery and shipment.planned_delivery:
        delta_days = (shipment.actual_delivery - shipment.planned_delivery).days
        return max(0.0, float(delta_days * 24.0))

    # 1. Check latest ShipmentDelay record
    latest_delay = (
        db.query(ShipmentDelay)
        .filter(ShipmentDelay.shipment_id == shipment.id)
        .order_by(ShipmentDelay.created_at.desc())
        .first()
    )
    if latest_delay and latest_delay.delay_hours and latest_delay.delay_hours > 0:
        return round(float(latest_delay.delay_hours), 1)

    # 2. Check DisruptionReport records
    latest_disruption = (
        db.query(DisruptionReport)
        .filter(DisruptionReport.shipment_id == shipment.id)
        .order_by(DisruptionReport.created_at.desc())
        .first()
    )
    if latest_disruption and latest_disruption.delay_hours and latest_disruption.delay_hours > 0:
        return round(float(latest_disruption.delay_hours), 1)

    # 3. Sum / Max of leg delays
    legs = (
        db.query(ShipmentLeg)
        .filter(ShipmentLeg.shipment_id == shipment.id)
        .order_by(ShipmentLeg.sequence)
        .all()
    )
    leg_delays = [l.delay_hours for l in legs if l.delay_hours and l.delay_hours > 0]
    if leg_delays:
        return round(float(sum(leg_delays)), 1)

    # 4. Difference between current_eta and planned_delivery
    if shipment.current_eta and shipment.planned_delivery:
        delta_days = (shipment.current_eta - shipment.planned_delivery).days
        if delta_days > 0:
            return round(float(delta_days * 24.0), 1)

    return 0.0


def compute_authoritative_shipment_contract(shipment: Shipment, db: Session) -> Dict[str, Any]:
    """
    Builds the authoritative canonical shipment payload across Sender, Transporter, and Receiver.
    Guarantees consistent IDs, names, delays, ETAs, leg progression, and lifecycle states.
    """
    # Authoritative carrier name
    transporter_name = "Karnataka-Tamil Nadu Express Logistics"
    if shipment.transporter_org and shipment.transporter_org.name:
        transporter_name = shipment.transporter_org.name
    elif shipment.carrier:
        transporter_name = shipment.carrier

    # Authoritative company names
    sender_name = shipment.company.name if shipment.company else "Bengaluru Manufacturing Ltd"
    receiver_name = "Chennai Central Distribution"
    if shipment.receiver_company and shipment.receiver_company.name:
        receiver_name = shipment.receiver_company.name
    elif shipment.destination and "chennai" in shipment.destination.lower():
        receiver_name = "Chennai Central Distribution"

    # Canonical shipment lifecycle status: PENDING -> ACCEPTED -> IN_TRANSIT -> ARRIVED -> DELIVERED
    canonical_status = shipment.assignment_status or "PENDING"
    if shipment.actual_delivery:
        canonical_status = "DELIVERED"

    # Fetch legs ordered by sequence
    legs = (
        db.query(ShipmentLeg)
        .filter(ShipmentLeg.shipment_id == shipment.id)
        .order_by(ShipmentLeg.sequence)
        .all()
    )

    # If all legs are completed and shipment has not been confirmed delivered yet, it is ARRIVED
    completed_legs = [l for l in legs if l.status == "COMPLETED"]
    total_leg_count = len(legs)
    completed_leg_count = len(completed_legs)

    if total_leg_count > 0 and completed_leg_count == total_leg_count and canonical_status not in ("DELIVERED", "CANCELLED", "REVOKED"):
        canonical_status = "ARRIVED"

    # Active leg resolution
    active_leg = None
    if legs:
        # 1. Leg marked ACTIVE or IN_TRANSIT or DELAYED
        active_leg = next((l for l in legs if l.status in ("ACTIVE", "IN_TRANSIT", "DELAYED")), None)
        # 2. If none, first SCHEDULED leg
        if not active_leg and completed_leg_count < total_leg_count:
            active_leg = next((l for l in legs if l.status == "SCHEDULED"), None)
        # 3. If all completed, the final leg
        if not active_leg and legs:
            active_leg = legs[-1]

    # Authoritative Delay and ETA
    total_delay_hours = get_authoritative_delay_hours(shipment, db)
    baseline_eta_str = str(shipment.planned_delivery) if shipment.planned_delivery else None
    
    current_eta_val = shipment.current_eta or shipment.planned_delivery
    if total_delay_hours > 0 and shipment.planned_delivery:
        # Ensure current_eta reflects the authoritative delay
        computed_eta_date = shipment.planned_delivery + timedelta(days=max(1, int(round(total_delay_hours / 24.0))))
        if not shipment.current_eta or shipment.current_eta < computed_eta_date:
            current_eta_val = computed_eta_date
    current_eta_str = str(current_eta_val) if current_eta_val else baseline_eta_str

    # Delivered quantity
    shipment_quantity = float(shipment.quantity or 100.0)
    delivered_quantity = shipment_quantity if canonical_status == "DELIVERED" else 0.0

    return {
        "shipment_id": shipment.id,
        "shipment_reference": shipment.external_shipment_id,
        "external_shipment_id": shipment.external_shipment_id,
        "sender_company_id": shipment.company_id,
        "sender_company_name": sender_name,
        "receiver_company_id": shipment.receiver_company_id,
        "receiver_company_name": receiver_name,
        "transporter_org_id": shipment.transporter_org_id,
        "transporter_name": transporter_name,
        "carrier": transporter_name,
        "shipment_status": canonical_status,
        "assignment_status": canonical_status,
        "active_leg_id": active_leg.id if active_leg else None,
        "active_leg_sequence": active_leg.sequence if active_leg else None,
        "total_leg_count": total_leg_count,
        "completed_leg_count": completed_leg_count,
        "baseline_eta": baseline_eta_str,
        "planned_delivery": baseline_eta_str,
        "current_eta": current_eta_str,
        "total_delay_hours": total_delay_hours,
        "destination_warehouse_id": shipment.destination_warehouse_id,
        "shipment_quantity": shipment_quantity,
        "quantity": shipment_quantity,
        "delivered_quantity": delivered_quantity,
        "last_updated_at": datetime.utcnow().isoformat(),
        "origin": shipment.origin,
        "destination": shipment.destination,
        "transport_mode": shipment.transport_mode or "ROAD",
        "distance_km": float(shipment.distance_km or 360.0),
        "weight_kg": float(shipment.weight_kg) if shipment.weight_kg else None,
        "order_date": str(shipment.order_date) if shipment.order_date else None,
        "actual_delivery": str(shipment.actual_delivery) if shipment.actual_delivery else None,
        "is_completed": canonical_status == "DELIVERED",
        "legs": [
            {
                "id": l.id,
                "sequence": l.sequence,
                "mode": l.mode,
                "origin": l.origin,
                "destination": l.destination,
                "carrier_name": transporter_name if (not l.carrier_name or l.carrier_name == "Apex Logistics Express") else l.carrier_name,
                "distance_km": float(l.distance_km or 0.0),
                "expected_duration_hrs": float(l.expected_duration_hrs or 0.0),
                "delay_hours": float(l.delay_hours or 0.0),
                "status": "ACTIVE" if l.status in ("ACTIVE", "IN_TRANSIT") else l.status,
                "scheduled_departure": l.scheduled_departure.isoformat() if l.scheduled_departure else None,
                "scheduled_arrival": l.scheduled_arrival.isoformat() if l.scheduled_arrival else None,
            }
            for l in legs
        ]
    }
