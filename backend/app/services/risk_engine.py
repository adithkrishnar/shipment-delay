from __future__ import annotations

import math
import numpy as np
from sqlalchemy.orm import Session
from app.models import Company, Shipment, Supplier, Product
from app.services.inventory_intelligence import analyze_product
from app.services.live_intelligence import weather, news, live_risk_fusion


def shipment_context(db: Session, company_id: int, shipment_id: int) -> dict:
    shipment = db.query(Shipment).filter(Shipment.company_id == company_id, Shipment.id == shipment_id).first()
    if not shipment:
        raise ValueError("Shipment not found")
    product = db.query(Product).filter(Product.id == shipment.product_id).first()

    # Derive actual reported delay days (shipment-delay ML prediction deactivated per project scope)
    delay_days = 0.0
    if shipment.current_eta and shipment.planned_delivery:
        day_diff = (shipment.current_eta - shipment.planned_delivery).days
        if day_diff > 0:
            delay_days = float(day_diff)
    delay_prob = 0.0
    risk = {
        "risk_tier": "HIGH" if (shipment.assignment_status or "").upper() == "DELAYED" else "LOW",
        "expected_delay_days": delay_days if delay_days > 0 else None,
        "top_risk_factors": [],
    }

    weather_res = weather(shipment.destination)
    news_res = news(shipment.destination)
    live_risk = live_risk_fusion(delay_prob, weather_res, news_res)
    live_risk_score = live_risk["live_risk_score"]

    inv = analyze_product(db, company_id, shipment.product_id, delay_days or 0)
    
    stockout_risk = inv.get("stockout_risk", "LOW")
    overstock_risk = inv.get("overstock_risk", "LOW")
    if live_risk_score >= 0.7 and stockout_risk in ("HIGH", "CRITICAL"):
        rec = "Expedite shipment and place emergency replenishment order"
    elif live_risk_score >= 0.7 and stockout_risk in ("LOW", "MEDIUM"):
        rec = "Monitor; place contingency replenishment order"
    elif live_risk_score < 0.4 and stockout_risk in ("HIGH", "CRITICAL"):
        rec = "Shortage unrelated to this shipment; investigate demand surge or place replenishment order"
    elif overstock_risk in ("HIGH", "CRITICAL"):
        rec = "Delay replenishment; existing inventory can absorb the delay"
    else:
        rec = "No action required; inventory adequate for expected delay duration"
        
    return {
        "shipment": {
            "id": shipment.id,
            "external_id": shipment.external_shipment_id,
            "origin": shipment.origin,
            "destination": shipment.destination,
            "quantity": shipment.quantity,
            "product_id": shipment.product_id,
            "product_name": product.name if product else None,
            "supplier_name": supplier.name if supplier else None,
            "shipping_mode": shipment.transport_mode,
        },
        "ml_prediction": risk,
        "delay": risk, # keep for backwards compatibility if needed
        "live_intelligence": {
            "weather": weather_res,
            "news": news_res
        },
        "live_risk": live_risk,
        "inventory_impact": inv,
        "recommended_action": rec,
        "model_source": entry.model_source
    }

def simulate(db: Session, company_id: int, product_id: int, demand_multiplier: float = 1.0, inventory_delta: float = 0.0, delay_days: float = 0.0, lead_time_delta: float = 0.0, incoming_delta: float = 0.0, reorder_delta: float = 0.0) -> dict:
    base = analyze_product(db, company_id, product_id, 0)
    daily = base["daily_demand"] * max(0, demand_multiplier)
    inventory = max(0, base["inventory_level"] + inventory_delta)
    incoming = max(0, base["incoming_quantity"] + incoming_delta)
    lead = max(1, base["lead_time_days"] + lead_time_delta + delay_days)
    std = base["demand_std"]
    safety = max(0, 1.65 * std * math.sqrt(lead))
    horizon = daily * lead
    raw_exp = (inventory + incoming - horizon - safety) / max(1, daily*2)
    clamped_exp = max(-50.0, min(50.0, float(raw_exp)))
    stockout = 1 / (1 + math.exp(clamped_exp))
    reorder = max(0, daily*30 + safety - inventory - incoming + reorder_delta)
    overstock = float(np.clip(max(0, inventory / max(1, daily*45)-1) * .75, 0, 1))
    return {"product_id": product_id, "baseline": base, "scenario": {"inventory_level":round(inventory,2),"daily_demand":round(daily,2),"incoming_quantity":round(incoming,2),"effective_lead_time_days":round(lead,2),"stockout_probability":round(float(stockout),4),"stockout_risk": _tier(float(stockout)),"overstock_probability":round(overstock,4),"overstock_risk":_tier(overstock),"recommended_order_quantity":int(math.ceil(reorder))}, "delta": {"stockout_probability_change":round(float(stockout-base["stockout_probability"]),4),"recommended_order_change":int(math.ceil(reorder)-base["recommended_order_quantity"])}}


def _tier(p: float) -> str:
    return "CRITICAL" if p >= .85 else "HIGH" if p >= .65 else "MEDIUM" if p >= .35 else "LOW"
