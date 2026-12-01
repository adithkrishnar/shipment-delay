import re
import secrets
from datetime import timedelta
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.user import User
from app.models.company import Company
from app.models.transporter_org import TransporterOrganization
from app.auth import security
from app.auth.deps import get_current_user
from pydantic import BaseModel

ROLE_ALIASES = {
    "sender": "sender",
    "manufacturer": "sender",
    "consignor": "sender",
    "transporter": "transporter",
    "carrier": "transporter",
    "3pl": "transporter",
    "receiver": "receiver",
    "warehouse": "receiver",
    "consignee": "receiver",
}

class UserCreate(BaseModel):
    email: str
    password: str
    company_name: str
    full_name: Optional[str] = None
    role: str


class TransporterEmployeeCreate(BaseModel):
    full_name: str
    email: str
    password: str


def _resolve_participant_role(user: User) -> str:
    participant_role = "company"
    company_name = (user.company.name if user.company else "").lower()
    email_lower = (user.email or "").lower()
    user_role_lower = (user.role or "").lower()
    stored_participant_role = (user.participant_role or "").lower()

    if user_role_lower == "transporter" or stored_participant_role == "transporter":
        participant_role = "transporter"
    elif stored_participant_role in ("sender", "manufacturer", "consignor"):
        participant_role = "sender"
    elif stored_participant_role in ("receiver", "consignee", "warehouse"):
        participant_role = "receiver"
    elif user_role_lower in ("sender", "consignor") or "sender" in email_lower or "manufacturing" in company_name:
        participant_role = "sender"
    elif user_role_lower in ("receiver", "consignee") or "receiver" in email_lower or "distribution" in company_name:
        participant_role = "receiver"
    return participant_role

router = APIRouter()

@router.post("/login")
def login_access_token(
    db: Session = Depends(get_db),
    form_data: OAuth2PasswordRequestForm = Depends()
):
    """
    OAuth2 compatible token login, get an access token for future requests.
    """
    username = (form_data.username or "").strip()
    user = db.query(User).filter(User.email == username).first()
    if not user and username:
        user = db.query(User).filter(func.lower(User.email) == username.lower()).first()
    if not user or not security.verify_password(form_data.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    elif not user.is_active:
        raise HTTPException(status_code=400, detail="Inactive user")
        
    access_token_expires = timedelta(minutes=security.ACCESS_TOKEN_EXPIRE_MINUTES)
    return {
        "access_token": security.create_access_token(
            user.id, expires_delta=access_token_expires
        ),
        "token_type": "bearer",
    }

@router.get("/me")
def read_users_me(current_user: User = Depends(get_current_user)):
    """
    Get current user profile with participant role classification.
    """
    participant_role = _resolve_participant_role(current_user)

    return {
        "id": current_user.id,
        "email": current_user.email,
        "full_name": current_user.full_name,
        "role": current_user.role or "company",
        "participant_role": participant_role,
        "carrier_name": current_user.carrier_name,
        "transporter_org_id": current_user.transporter_org_id,
        "company_id": current_user.company_id,
        "is_superuser": current_user.is_superuser
    }

@router.post("/register")
def register_user(user_in: UserCreate, db: Session = Depends(get_db)):
    """
    Register a new user under one of the three stakeholder roles:
    - Manufacturer / Consignor ('sender')
    - Transporter / 3PL Carrier ('transporter')
    - Warehouse / Receiver ('receiver')
    """
    raw_role = (user_in.role or "").strip().lower()
    normalized_role = ROLE_ALIASES.get(raw_role)
    if not normalized_role:
        raise HTTPException(
            status_code=400,
            detail="Invalid role selected. Please choose Manufacturer / Consignor, Transporter / 3PL Carrier, or Warehouse / Receiver.",
        )

    email = (user_in.email or "").strip().lower()
    if not email or "@" not in email or "." not in email.split("@")[-1]:
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")

    company_name = (user_in.company_name or "").strip()
    if len(company_name) < 2:
        raise HTTPException(status_code=400, detail="Company name must be at least 2 characters.")

    full_name = None
    if user_in.full_name is not None:
        full_name = user_in.full_name.strip()
        if not full_name:
            raise HTTPException(status_code=400, detail="Full name is required.")

    if not user_in.password or len(user_in.password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters long.")

    existing_user = db.query(User).filter(func.lower(User.email) == email).first()
    if existing_user:
        raise HTTPException(
            status_code=400,
            detail="An account with this email address already exists.",
        )

    if normalized_role == "transporter":
        existing_org = db.query(TransporterOrganization).filter(
            func.lower(TransporterOrganization.name) == company_name.lower()
        ).first()
        if existing_org:
            raise HTTPException(
                status_code=400,
                detail="A transporter organization with this name already exists.",
            )

        base_code = re.sub(r"[^A-Z0-9]", "", company_name.upper())[:6] or "TRN"
        carrier_code = base_code
        if db.query(TransporterOrganization).filter(TransporterOrganization.code == carrier_code).first():
            carrier_code = f"{base_code[:4]}{secrets.token_hex(2).upper()}"

        transporter_org = TransporterOrganization(
            name=company_name,
            code=carrier_code,
            contact_email=email,
            is_active=True,
        )
        db.add(transporter_org)
        db.flush()

        user = User(
            email=email,
            full_name=full_name,
            hashed_password=security.get_password_hash(user_in.password),
            role="transporter",
            participant_role="transporter",
            carrier_name=transporter_org.name,
            transporter_org_id=transporter_org.id,
            company_id=None,
            is_superuser=False,
            is_active=True,
        )
    else:
        existing_company = db.query(Company).filter(
            func.lower(Company.name) == company_name.lower()
        ).first()
        if existing_company:
            raise HTTPException(
                status_code=400,
                detail="A company with this name already exists.",
            )

        industry = (
            "Manufacturing / Consignor"
            if normalized_role == "sender"
            else "Warehouse / Distribution"
        )
        company = Company(
            name=company_name,
            industry=industry,
            is_demo=0,
        )
        db.add(company)
        db.flush()

        user = User(
            email=email,
            full_name=full_name,
            hashed_password=security.get_password_hash(user_in.password),
            role="company",
            participant_role=normalized_role,
            company_id=company.id,
            transporter_org_id=None,
            is_superuser=False,
            is_active=True,
        )

    db.add(user)
    try:
        db.commit()
        db.refresh(user)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=400,
            detail="Registration conflicted with existing account or organization constraints.",
        )

    access_token_expires = timedelta(minutes=security.ACCESS_TOKEN_EXPIRE_MINUTES)
    return {
        "access_token": security.create_access_token(
            user.id, expires_delta=access_token_expires
        ),
        "token_type": "bearer",
        "role": user.role,
        "participant_role": user.participant_role,
    }


@router.post("/create-transporter", status_code=201)
def create_transporter_employee(
    payload: TransporterEmployeeCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Manufacturer administrator creates a transporter employee account under their existing company.
    Does not create a new Company or a separate TransporterOrganization.
    """
    caller_role = _resolve_participant_role(current_user)
    if not current_user.is_superuser:
        if current_user.role == "transporter" or caller_role == "transporter":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: Transporter accounts cannot create employee accounts.",
            )
        if caller_role == "receiver":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: Only Manufacturer administrators can create transporter employee accounts.",
            )
        if current_user.role != "company":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: Not authorized to create transporter employee accounts.",
            )

    if not current_user.company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Manufacturer administrator must belong to a valid company.",
        )

    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    if not company:
        raise HTTPException(status_code=404, detail="Manufacturer company not found.")

    full_name = (payload.full_name or "").strip()
    if len(full_name) < 2:
        raise HTTPException(status_code=400, detail="Full name must be at least 2 characters.")

    email = (payload.email or "").strip().lower()
    if not email or "@" not in email or "." not in email.split("@")[-1]:
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")

    if not payload.password or len(payload.password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters long.")

    existing_user = db.query(User).filter(func.lower(User.email) == email).first()
    if existing_user:
        raise HTTPException(
            status_code=400,
            detail="An account with this email address already exists.",
        )

    transporter_user = User(
        email=email,
        full_name=full_name,
        hashed_password=security.get_password_hash(payload.password),
        role="transporter",
        participant_role="transporter",
        carrier_name=company.name,
        company_id=company.id,
        transporter_org_id=None,
        is_superuser=False,
        is_active=True,
    )
    db.add(transporter_user)
    try:
        db.commit()
        db.refresh(transporter_user)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=400,
            detail="Could not create transporter employee due to database constraint violation.",
        )

    return {
        "id": transporter_user.id,
        "email": transporter_user.email,
        "full_name": transporter_user.full_name,
        "role": transporter_user.role,
        "participant_role": transporter_user.participant_role,
        "company_id": transporter_user.company_id,
        "company_name": company.name,
        "transporter_org_id": transporter_user.transporter_org_id,
        "is_active": transporter_user.is_active,
    }


@router.get("/company-transporters")
def list_company_transporters(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Lists transporter employees belonging to the authenticated Manufacturer's company.
    """
    caller_role = _resolve_participant_role(current_user)
    if not current_user.is_superuser:
        if current_user.role != "company" or caller_role == "receiver":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: Only Manufacturer administrators can view company transporter employees.",
            )

    if not current_user.company_id:
        return []

    employees = (
        db.query(User)
        .filter(
            User.company_id == current_user.company_id,
            User.role == "transporter",
        )
        .order_by(User.id.desc())
        .all()
    )
    return [
        {
            "id": emp.id,
            "email": emp.email,
            "full_name": emp.full_name,
            "role": emp.role,
            "participant_role": emp.participant_role or "transporter",
            "company_id": emp.company_id,
            "transporter_org_id": emp.transporter_org_id,
            "is_active": emp.is_active,
        }
        for emp in employees
    ]
