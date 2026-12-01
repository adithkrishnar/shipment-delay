"""
SQLAlchemy engine, session, and declarative base.

Uses SQLite for local development. `DATABASE_URL` can be pointed at a
PostgreSQL connection string with no code changes elsewhere in the app.
"""
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

from app.config import settings

connect_args = {"check_same_thread": False} if settings.DATABASE_URL.startswith("sqlite") else {}

engine = create_engine(settings.DATABASE_URL, connect_args=connect_args)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


def get_db():
    """FastAPI dependency that yields a DB session and always closes it."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db():
    """Create all tables. Safe to call repeatedly (no-op if tables exist)."""
    # Import models so they register on Base.metadata before create_all runs.
    from app import models  # noqa: F401
    from sqlalchemy import inspect, text

    Base.metadata.create_all(bind=engine)

    # Automatic schema evolution for new columns
    try:
        insp = inspect(engine)
        table_names = insp.get_table_names()
        if "shipments" in table_names:
            cols = [c["name"] for c in insp.get_columns("shipments")]
            with engine.begin() as conn:
                if "receiver_company_id" not in cols:
                    conn.execute(text("ALTER TABLE shipments ADD COLUMN receiver_company_id INTEGER"))
                if "destination_warehouse_id" not in cols:
                    conn.execute(text("ALTER TABLE shipments ADD COLUMN destination_warehouse_id INTEGER"))
        if "users" in table_names:
            user_cols_info = insp.get_columns("users")
            user_cols = [c["name"] for c in user_cols_info]
            with engine.begin() as conn:
                if "full_name" not in user_cols:
                    conn.execute(text("ALTER TABLE users ADD COLUMN full_name VARCHAR(255)"))
                if "participant_role" not in user_cols:
                    conn.execute(text("ALTER TABLE users ADD COLUMN participant_role VARCHAR(50)"))

            # Ensure SQLite users.company_id allows NULL for standalone 3PL carrier accounts
            if settings.DATABASE_URL.startswith("sqlite"):
                company_col = next((c for c in user_cols_info if c["name"] == "company_id"), None)
                if company_col and company_col.get("nullable") is False:
                    with engine.begin() as conn:
                        conn.execute(text("PRAGMA foreign_keys=OFF"))
                        conn.execute(text("""
                            CREATE TABLE users_migrated (
                                id INTEGER NOT NULL PRIMARY KEY,
                                email VARCHAR(255) NOT NULL,
                                hashed_password VARCHAR(255) NOT NULL,
                                full_name VARCHAR(255),
                                is_active BOOLEAN,
                                is_superuser BOOLEAN,
                                role VARCHAR(50) NOT NULL DEFAULT 'company',
                                participant_role VARCHAR(50),
                                carrier_name VARCHAR(120),
                                company_id INTEGER REFERENCES companies(id) ON DELETE CASCADE,
                                transporter_org_id INTEGER REFERENCES transporter_organizations(id) ON DELETE SET NULL
                            )
                        """))
                        conn.execute(text("""
                            INSERT INTO users_migrated (
                                id, email, hashed_password, full_name, is_active, is_superuser,
                                role, participant_role, carrier_name, company_id, transporter_org_id
                            )
                            SELECT
                                id, email, hashed_password, full_name, is_active, is_superuser,
                                COALESCE(role, 'company'), participant_role, carrier_name, company_id, transporter_org_id
                            FROM users
                        """))
                        conn.execute(text("DROP TABLE users"))
                        conn.execute(text("ALTER TABLE users_migrated RENAME TO users"))
                        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_email ON users (email)"))
                        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_users_id ON users (id)"))
                        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_users_company_id ON users (company_id)"))
                        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_users_transporter_org_id ON users (transporter_org_id)"))
                        conn.execute(text("PRAGMA foreign_keys=ON"))
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning("Schema column check notice: %s", e)
