"""
End-to-End Verification Suite for 3-Stakeholder Role Registration & RBAC Isolation.
Covers:
1. Manufacturer / Consignor registration, company association, and role resolution
2. Transporter / 3PL Carrier registration, org association, and role resolution
3. Warehouse / Receiver registration, company association, and role resolution
4. Role & profile persistence across logout and login
5. Invalid role, password, email, and company name validation
6. Duplicate email & duplicate organization handling
7. Existing seeded user login compatibility
8. Role-based access restrictions & multi-company data isolation
"""
import pytest
from app.database import Base, SessionLocal, engine
from app.main import app
from app.models import Company, User, TransporterOrganization
from app.services.demo_seeder import ensure_demo_accounts_seeded


@pytest.fixture()
def auth_client():
    """TestClient with real JWT authentication (no mocked get_current_user override)."""
    saved_overrides = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    from fastapi.testclient import TestClient
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(saved_overrides)
        Base.metadata.drop_all(bind=engine)


def _auth_header(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_manufacturer_registration_and_login_persistence(auth_client):
    reg = auth_client.post(
        "/api/v1/auth/register",
        json={
            "company_name": "Apex Fabrication Works",
            "full_name": "Alice Producer",
            "email": "alice@apexfab.com",
            "password": "password123",
            "role": "sender",
        },
    )
    assert reg.status_code == 200, reg.text
    token = reg.json()["access_token"]
    assert reg.json()["role"] == "company"
    assert reg.json()["participant_role"] == "sender"

    # Verify /me immediately after registration
    me = auth_client.get("/api/v1/auth/me", headers=_auth_header(token))
    assert me.status_code == 200
    profile = me.json()
    assert profile["email"] == "alice@apexfab.com"
    assert profile["full_name"] == "Alice Producer"
    assert profile["role"] == "company"
    assert profile["participant_role"] == "sender"
    assert profile["company_id"] is not None
    assert profile["transporter_org_id"] is None

    # Verify company association in DB
    db = SessionLocal()
    try:
        comp = db.query(Company).filter(Company.id == profile["company_id"]).first()
        assert comp is not None
        assert comp.name == "Apex Fabrication Works"
        assert "Manufacturing" in (comp.industry or "")
    finally:
        db.close()

    # Logout & re-login persistence check
    login_resp = auth_client.post(
        "/api/v1/auth/login",
        data={"username": "alice@apexfab.com", "password": "password123"},
    )
    assert login_resp.status_code == 200
    re_me = auth_client.get(
        "/api/v1/auth/me", headers=_auth_header(login_resp.json()["access_token"])
    ).json()
    assert re_me["participant_role"] == "sender"
    assert re_me["full_name"] == "Alice Producer"
    assert re_me["company_id"] == profile["company_id"]


def test_transporter_registration_and_isolation(auth_client):
    reg = auth_client.post(
        "/api/v1/auth/register",
        json={
            "company_name": "SwiftLine 3PL Carriers",
            "full_name": "Bob Carrier",
            "email": "bob@swiftline.com",
            "password": "password123",
            "role": "transporter",
        },
    )
    assert reg.status_code == 200, reg.text
    token = reg.json()["access_token"]
    assert reg.json()["role"] == "transporter"
    assert reg.json()["participant_role"] == "transporter"

    me = auth_client.get("/api/v1/auth/me", headers=_auth_header(token)).json()
    assert me["role"] == "transporter"
    assert me["participant_role"] == "transporter"
    assert me["full_name"] == "Bob Carrier"
    assert me["company_id"] is None
    assert me["transporter_org_id"] is not None
    assert me["carrier_name"] == "SwiftLine 3PL Carriers"

    # Verify TransporterOrganization record created
    db = SessionLocal()
    try:
        org = db.query(TransporterOrganization).filter(
            TransporterOrganization.id == me["transporter_org_id"]
        ).first()
        assert org is not None
        assert org.name == "SwiftLine 3PL Carriers"
    finally:
        db.close()

    # Transporter can access assigned shipments (0 initially), blocked from company endpoints
    assigned = auth_client.get("/api/v1/transporter/assigned-shipments", headers=_auth_header(token))
    assert assigned.status_code == 200
    assert assigned.json() == []

    inv_blocked = auth_client.get("/api/inventory/overview/1", headers=_auth_header(token))
    assert inv_blocked.status_code == 403

    demand_blocked = auth_client.get("/api/demand/forecast/1", headers=_auth_header(token))
    assert demand_blocked.status_code == 403


def test_warehouse_registration_and_cross_company_isolation(auth_client):
    # Register Manufacturer A
    reg_a = auth_client.post(
        "/api/v1/auth/register",
        json={
            "company_name": "Titan Makers Ltd",
            "full_name": "Mfg User",
            "email": "mfg@titan.com",
            "password": "password123",
            "role": "sender",
        },
    )
    assert reg_a.status_code == 200
    tok_a = reg_a.json()["access_token"]
    comp_a = auth_client.get("/api/v1/auth/me", headers=_auth_header(tok_a)).json()["company_id"]

    # Register Warehouse C
    reg_c = auth_client.post(
        "/api/v1/auth/register",
        json={
            "company_name": "Metro Storage Hub",
            "full_name": "Carol Receiver",
            "email": "carol@metrohub.com",
            "password": "password123",
            "role": "receiver",
        },
    )
    assert reg_c.status_code == 200
    tok_c = reg_c.json()["access_token"]
    me_c = auth_client.get("/api/v1/auth/me", headers=_auth_header(tok_c)).json()
    assert me_c["role"] == "company"
    assert me_c["participant_role"] == "receiver"
    assert me_c["full_name"] == "Carol Receiver"
    comp_c = me_c["company_id"]
    assert comp_c != comp_a

    # Re-login check for Warehouse
    login_c = auth_client.post(
        "/api/v1/auth/login",
        data={"username": "carol@metrohub.com", "password": "password123"},
    )
    assert login_c.status_code == 200
    assert auth_client.get(
        "/api/v1/auth/me", headers=_auth_header(login_c.json()["access_token"])
    ).json()["participant_role"] == "receiver"

    # Cross-company data isolation: Warehouse C cannot read Manufacturer A's inventory or demand or shipments
    assert auth_client.get(f"/api/inventory/overview/{comp_a}", headers=_auth_header(tok_c)).status_code == 403
    assert auth_client.get(f"/api/demand/forecast/{comp_a}", headers=_auth_header(tok_c)).status_code == 403
    assert auth_client.get(f"/api/shipments/{comp_a}", headers=_auth_header(tok_c)).status_code == 403

    # Warehouse C cannot access Transporter endpoints
    assert auth_client.get("/api/v1/transporter/assigned-shipments", headers=_auth_header(tok_c)).status_code == 403


def test_validation_and_duplicate_handling(auth_client):
    # Invalid role
    bad_role = auth_client.post(
        "/api/v1/auth/register",
        json={
            "company_name": "Bad Role Co",
            "full_name": "Test User",
            "email": "badrole@test.com",
            "password": "password123",
            "role": "superuser",
        },
    )
    assert bad_role.status_code == 400
    assert "Invalid role" in bad_role.json()["detail"]

    # Missing role
    no_role = auth_client.post(
        "/api/v1/auth/register",
        json={
            "company_name": "No Role Co",
            "full_name": "Test User",
            "email": "norole@test.com",
            "password": "password123",
        },
    )
    assert no_role.status_code == 422

    # Short password
    short_pw = auth_client.post(
        "/api/v1/auth/register",
        json={
            "company_name": "Short PW Co",
            "full_name": "Test User",
            "email": "short@test.com",
            "password": "123",
            "role": "receiver",
        },
    )
    assert short_pw.status_code == 400

    # Valid registration then duplicate email + duplicate company
    ok = auth_client.post(
        "/api/v1/auth/register",
        json={
            "company_name": "Unique Corp",
            "full_name": "First User",
            "email": "dup@unique.com",
            "password": "password123",
            "role": "sender",
        },
    )
    assert ok.status_code == 200

    dup_email = auth_client.post(
        "/api/v1/auth/register",
        json={
            "company_name": "Other Corp",
            "full_name": "Second User",
            "email": "DUP@unique.com",
            "password": "password123",
            "role": "receiver",
        },
    )
    assert dup_email.status_code == 400
    assert "already exists" in dup_email.json()["detail"].lower()

    dup_comp = auth_client.post(
        "/api/v1/auth/register",
        json={
            "company_name": "unique corp",
            "full_name": "Third User",
            "email": "third@unique.com",
            "password": "password123",
            "role": "receiver",
        },
    )
    assert dup_comp.status_code == 400


def test_existing_seeded_accounts_still_work(auth_client, monkeypatch):
    import app.services.demo_seeder as ds
    monkeypatch.setattr(ds, "ensure_baseline_data_and_models", lambda db: None)

    db = SessionLocal()
    try:
        ensure_demo_accounts_seeded(db)
    finally:
        db.close()

    cases = [
        ("sender@companyA.com", "sender123", "sender"),
        ("transporter@companyB.com", "transporter123", "transporter"),
        ("receiver@companyC.com", "receiver123", "receiver"),
    ]
    for email, pw, expected_role in cases:
        resp = auth_client.post("/api/v1/auth/login", data={"username": email, "password": pw})
        assert resp.status_code == 200
        me = auth_client.get("/api/v1/auth/me", headers=_auth_header(resp.json()["access_token"])).json()
        assert me["participant_role"] == expected_role


def test_manufacturer_creates_transporter_employee_end_to_end(auth_client):
    # 1. Register Manufacturer (Apex Manufacturing Pvt. Ltd.) & Receiver (GreenCart Distribution Pvt. Ltd.)
    reg_mfg = auth_client.post(
        "/api/v1/auth/register",
        json={
            "company_name": "Apex Manufacturing Pvt. Ltd.",
            "full_name": "Vikram Admin",
            "email": "admin@apexmfg.com",
            "password": "password123",
            "role": "sender",
        },
    )
    assert reg_mfg.status_code == 200, reg_mfg.text
    mfg_token = reg_mfg.json()["access_token"]
    mfg_me = auth_client.get("/api/v1/auth/me", headers=_auth_header(mfg_token)).json()
    apex_company_id = mfg_me["company_id"]

    reg_rec = auth_client.post(
        "/api/v1/auth/register",
        json={
            "company_name": "GreenCart Distribution Pvt. Ltd.",
            "full_name": "Priya Receiver",
            "email": "ops@greencart.com",
            "password": "password123",
            "role": "receiver",
        },
    )
    assert reg_rec.status_code == 200, reg_rec.text
    rec_token = reg_rec.json()["access_token"]
    rec_me = auth_client.get("/api/v1/auth/me", headers=_auth_header(rec_token)).json()
    greencart_company_id = rec_me["company_id"]
    assert greencart_company_id != apex_company_id

    db = SessionLocal()
    try:
        company_count_before = db.query(Company).count()
        org_count_before = db.query(TransporterOrganization).count()
    finally:
        db.close()

    # 2. Manufacturer creates a Transporter employee under Apex Manufacturing
    create_emp = auth_client.post(
        "/api/v1/auth/create-transporter",
        headers=_auth_header(mfg_token),
        json={
            "full_name": "Rajesh Fleet",
            "email": "rajesh@apexmfg.com",
            "password": "driver123",
        },
    )
    assert create_emp.status_code == 201, create_emp.text
    emp_data = create_emp.json()
    assert emp_data["role"] == "transporter"
    assert emp_data["participant_role"] == "transporter"
    assert emp_data["company_id"] == apex_company_id
    assert emp_data["transporter_org_id"] is None
    assert emp_data["full_name"] == "Rajesh Fleet"
    assert emp_data["email"] == "rajesh@apexmfg.com"

    # Verify no new Company or TransporterOrganization was created
    db = SessionLocal()
    try:
        assert db.query(Company).count() == company_count_before
        assert db.query(TransporterOrganization).count() == org_count_before
        emp_row = db.query(User).filter(User.email == "rajesh@apexmfg.com").first()
        assert emp_row is not None
        assert emp_row.company_id == apex_company_id
        assert emp_row.role == "transporter"
        assert emp_row.transporter_org_id is None
    finally:
        db.close()

    # Duplicate email prevention
    dup_emp = auth_client.post(
        "/api/v1/auth/create-transporter",
        headers=_auth_header(mfg_token),
        json={
            "full_name": "Rajesh Duplicate",
            "email": "RAJESH@apexmfg.com",
            "password": "driver123",
        },
    )
    assert dup_emp.status_code == 400
    assert "already exists" in dup_emp.json()["detail"].lower()

    # Receiver cannot create transporter employee
    rec_forbidden = auth_client.post(
        "/api/v1/auth/create-transporter",
        headers=_auth_header(rec_token),
        json={"full_name": "Unauth", "email": "unauth@greencart.com", "password": "password123"},
    )
    assert rec_forbidden.status_code == 403

    # 3. Manufacturer dispatches an in-house shipment to GreenCart Distribution
    disp = auth_client.post(
        f"/api/shipments/{apex_company_id}",
        headers=_auth_header(mfg_token),
        json={
            "receiver_company_id": greencart_company_id,
            "origin": "Apex Bengaluru Plant",
            "destination": "GreenCart Chennai DC",
            "transport_mode": "ROAD",
            "quantity": 50,
            "transporter_org_id": None,
            "carrier": "Apex Manufacturing Pvt. Ltd.",
        },
    )
    assert disp.status_code == 201, disp.text
    shipment_id = disp.json()["id"]

    # 4. Log in with the new Transporter employee credentials
    emp_login = auth_client.post(
        "/api/v1/auth/login",
        data={"username": "rajesh@apexmfg.com", "password": "driver123"},
    )
    assert emp_login.status_code == 200
    emp_token = emp_login.json()["access_token"]
    emp_me = auth_client.get("/api/v1/auth/me", headers=_auth_header(emp_token)).json()
    assert emp_me["role"] == "transporter"
    assert emp_me["participant_role"] == "transporter"
    assert emp_me["company_id"] == apex_company_id

    # Transporter cannot create employees or access company inventory/demand/dispatch endpoints
    assert auth_client.post(
        "/api/v1/auth/create-transporter",
        headers=_auth_header(emp_token),
        json={"full_name": "X", "email": "x2@apexmfg.com", "password": "password123"},
    ).status_code == 403
    assert auth_client.get(f"/api/inventory/overview/{apex_company_id}", headers=_auth_header(emp_token)).status_code == 403
    assert auth_client.get(f"/api/demand/forecast/{apex_company_id}", headers=_auth_header(emp_token)).status_code == 403
    assert auth_client.get(f"/api/demand/forecast/{greencart_company_id}", headers=_auth_header(emp_token)).status_code == 403
    assert auth_client.get(f"/api/companies/{apex_company_id}", headers=_auth_header(emp_token)).status_code == 403
    assert auth_client.get(f"/api/dashboard/{apex_company_id}", headers=_auth_header(emp_token)).status_code == 403
    assert auth_client.get(f"/api/recommendations/{apex_company_id}", headers=_auth_header(emp_token)).status_code == 403
    assert auth_client.post(
        f"/api/shipments/{apex_company_id}",
        headers=_auth_header(emp_token),
        json={"origin": "A", "destination": "B"},
    ).status_code == 403

    # Manufacturer can list company transporters; transporter cannot
    emp_list_resp = auth_client.get("/api/v1/auth/company-transporters", headers=_auth_header(mfg_token))
    assert emp_list_resp.status_code == 200
    assert any(u["email"] == "rajesh@apexmfg.com" for u in emp_list_resp.json())
    assert auth_client.get("/api/v1/auth/company-transporters", headers=_auth_header(emp_token)).status_code == 403

    # Transporter CAN access Apex's assigned shipments and legs
    assigned = auth_client.get("/api/v1/transporter/assigned-shipments", headers=_auth_header(emp_token))
    assert assigned.status_code == 200
    shipments_list = assigned.json()
    assert len(shipments_list) == 1
    assert shipments_list[0]["shipment_id"] == shipment_id
    assert all(leg["is_assigned_to_caller"] for leg in shipments_list[0]["legs"])

    legs_resp = auth_client.get(f"/api/v1/transporter/shipments/{shipment_id}/legs", headers=_auth_header(emp_token))
    assert legs_resp.status_code == 200
    legs_data = legs_resp.json()
    assert len(legs_data) >= 1

    # Transporter CAN start transit, report disruption on assigned leg, and mark arrived
    start_resp = auth_client.post(
        f"/api/v1/transporter/shipments/{shipment_id}/assignment-action",
        headers=_auth_header(emp_token),
        json={"action": "START_TRANSIT"},
    )
    assert start_resp.status_code == 200, start_resp.text

    first_leg_id = legs_data[0]["id"]
    disrupt_resp = auth_client.post(
        f"/api/v1/transporter/shipments/{shipment_id}/legs/{first_leg_id}/report-disruption",
        headers=_auth_header(emp_token),
        json={"delay_hours": 4.0, "disruption_reason": "Highway checkpoint delay"},
    )
    assert disrupt_resp.status_code == 200, disrupt_resp.text

    arrived_resp = auth_client.post(
        f"/api/v1/transporter/shipments/{shipment_id}/assignment-action",
        headers=_auth_header(emp_token),
        json={"action": "MARK_ARRIVED"},
    )
    assert arrived_resp.status_code == 200, arrived_resp.text
    assert arrived_resp.json()["assignment_status"] == "ARRIVED"

    # Both Receiver (GreenCart) and Sender (Apex) recent-disruptions must ONLY contain their 1 shipment,
    # NOT unrelated seeded demo corridors (e.g. DC-PO-*, SH-BLR-2026-0002, SH-BLR-2026-0003).
    rec_dis_resp = auth_client.get("/api/v1/transporter/recent-disruptions", headers=_auth_header(rec_token))
    assert rec_dis_resp.status_code == 200
    rec_dis = rec_dis_resp.json()
    assert len(rec_dis) == 1
    assert rec_dis[0]["shipment_id"] == shipment_id

    mfg_dis_resp = auth_client.get("/api/v1/transporter/recent-disruptions", headers=_auth_header(mfg_token))
    assert mfg_dis_resp.status_code == 200
    mfg_dis = mfg_dis_resp.json()
    assert len(mfg_dis) == 1
    assert mfg_dis[0]["shipment_id"] == shipment_id

    # Receiver (GreenCart) with no pre-registered catalog/warehouse can confirm physical delivery
    conf_resp = auth_client.post(
        f"/api/shipments/{shipment_id}/confirm-delivery",
        headers=_auth_header(rec_token),
        json={},
    )
    assert conf_resp.status_code == 200, conf_resp.text
    conf_data = conf_resp.json()
    assert conf_data["assignment_status"] == "DELIVERED"
    assert conf_data["new_inventory_level"] == 50.0
