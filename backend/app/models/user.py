from sqlalchemy import Column, String, Boolean, ForeignKey, Integer
from sqlalchemy.orm import relationship

from app.database import Base

class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), unique=True, index=True, nullable=False)
    hashed_password = Column(String(255), nullable=False)
    full_name = Column(String(255), nullable=True)
    is_active = Column(Boolean, default=True)
    is_superuser = Column(Boolean, default=False)
    role = Column(String(50), default="company", nullable=False)  # "company" or "transporter"
    participant_role = Column(String(50), nullable=True)  # "sender", "receiver", or "transporter"
    carrier_name = Column(String(120), nullable=True)  # e.g. "Blue Dart", "Maersk", "DHL"
    
    company_id = Column(Integer, ForeignKey("companies.id", ondelete="CASCADE"), nullable=True, index=True)
    transporter_org_id = Column(Integer, ForeignKey("transporter_organizations.id", ondelete="SET NULL"), nullable=True, index=True)
    
    company = relationship("Company")
    transporter_org = relationship("TransporterOrganization", back_populates="users")
