from app.auth.deps import get_current_user, verify_company_access
from app.models.user import User
from datetime import date
import json
import numpy as np
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import Company, Product, Sale, Shipment, Supplier, InventoryRecord
from app.services.inventory_intelligence import company_inventory, inventory_summary
from app.services.supplier_intelligence import analyze_suppliers
from app.services.recommendation_engine import generate_recommendations
from app.services.explain_service import generate_situation_explanation
router = APIRouter(prefix='/api/dashboard', tags=['dashboard'])

@router.get('/{company_id}')
def dashboard(company_id: int, db: Session=Depends(get_db), *, current_user: User=Depends(get_current_user)):
    verify_company_access(company_id, current_user)
    c = db.query(Company).filter(Company.id == company_id).first()
    if not c:
        raise HTTPException(404, 'Company not found')
    products = db.query(Product).filter(Product.company_id == company_id).count()
    shipments = db.query(Shipment).filter(Shipment.company_id == company_id).all()
    suppliers = analyze_suppliers(db, company_id)
    inv = company_inventory(db, company_id)
    risk_counts = {'LOW': 0, 'MEDIUM': 0, 'HIGH': 0, 'CRITICAL': 0}
    entry = None
    for s in shipments:
        status_val = (s.assignment_status or '').upper()
        if status_val == 'DELAYED':
            risk_counts['HIGH'] += 1
        else:
            risk_counts['LOW'] += 1
    has_inventory = db.query(InventoryRecord).filter(InventoryRecord.company_id == company_id).first() is not None
    total_inventory = sum((x['inventory_level'] for x in inv)) if has_inventory else 0
    products_db = db.query(Product).filter(Product.company_id == company_id).all()
    product_costs = {p.id: float(p.unit_cost or 0) for p in products_db}
    inv_value = sum((x['inventory_level'] * product_costs.get(x['product_id'], 0) for x in inv)) if has_inventory else 0
    recommendations = generate_recommendations(db, company_id)
    
    # Do not penalize health for missing data, only for actual risks
    stockout_risks = inventory_summary(inv).get('stockout_high', 0) if has_inventory else 0
    health = max(0, min(100, 100 - risk_counts.get('CRITICAL', 0) * 3 - risk_counts.get('HIGH', 0) * 1.5 - stockout_risks * 2))
    
    # Extra Visual Data
    demand_trend = []
    sales = db.query(Sale).filter(Sale.company_id == company_id).all()
    if sales:
        import pandas as pd
        df = pd.DataFrame([{"date": s.date, "quantity": s.quantity} for s in sales])
        df["date"] = pd.to_datetime(df["date"])
        grouped = df.groupby(df["date"].dt.to_period("M"))["quantity"].sum().reset_index()
        demand_trend = [{"date": str(row["date"]), "quantity": int(row["quantity"])} for _, row in grouped.iterrows()]
        
    on_time_vs_late = []
    if shipments:
        on_time = sum(1 for s in shipments if s.actual_delivery and s.actual_delivery <= s.planned_delivery)
        late = sum(1 for s in shipments if s.actual_delivery and s.actual_delivery > s.planned_delivery)
        pending = sum(1 for s in shipments if not s.actual_delivery)
        on_time_vs_late = [
            {"name": "On Time", "value": on_time, "fill": "var(--status-healthy)"},
            {"name": "Late", "value": late, "fill": "var(--status-critical)"},
            {"name": "Pending", "value": pending, "fill": "var(--status-watch)"}
        ]
        
    from app.services.anomaly_detection import detect_anomalies
    anoms = detect_anomalies(db, company_id, limit=500)
    anomaly_categories = {}
    for a in anoms:
        cat = a.get("category", "Other")
        anomaly_categories[cat] = anomaly_categories.get(cat, 0) + 1
    anomaly_categories_list = [{"name": k, "count": v} for k, v in anomaly_categories.items()]
    
    return {
        'company': {'id': c.id, 'name': c.name, 'industry': c.industry, 'currency': c.default_currency}, 
        'kpis': {
            'products': products, 
            'shipments': len(shipments), 
            'has_shipments': len(shipments) > 0,
            'high_risk_shipments': risk_counts.get('HIGH', 0) + risk_counts.get('CRITICAL', 0) if len(shipments) > 0 else None, 
            'stockout_risks': stockout_risks if has_inventory else None, 
            'inventory_units': round(total_inventory, 2) if has_inventory else None, 
            'has_inventory': has_inventory,
            'inventory_value': round(inv_value, 2) if has_inventory else None, 
            'supply_chain_health': round(health, 1), 
            'supplier_count': len(suppliers)
        }, 
        'shipment_risk_distribution': risk_counts if len(shipments) > 0 else {}, 
        'inventory_summary': inventory_summary(inv) if has_inventory else {}, 
        'top_suppliers': suppliers[:6], 
        'top_recommendations': recommendations[:6], 
        'model_source': entry.model_source if entry else None,
        'demand_trend': demand_trend,
        'inventory_by_product': sorted([{"name": i["product_name"], "level": i["inventory_level"], "safety": i.get("safety_stock", 0)} for i in inv], key=lambda x: x["level"], reverse=True)[:10] if has_inventory else [],
        'on_time_vs_late': on_time_vs_late,
        'anomaly_categories': anomaly_categories_list
    }

@router.get('/{company_id}/explain')
def explain_dashboard(company_id: int, db: Session=Depends(get_db), *, current_user: User=Depends(get_current_user)):
    verify_company_access(company_id, current_user)
    data = dashboard(company_id, db, current_user=current_user)
    explanation = generate_situation_explanation(kpis=data.get('kpis', {}), risk_counts=data.get('shipment_risk_distribution', {}), inventory_summary=data.get('inventory_summary', {}), recommendations=data.get('top_recommendations', []))
    return {'explanation': explanation}