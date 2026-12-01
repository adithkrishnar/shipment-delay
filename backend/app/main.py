from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import settings
from app.database import init_db, SessionLocal
from app.services.demo_seeder import ensure_demo_accounts_seeded
from app.routes import companies, demand, demo, health, models, shipments, upload, intelligence, simulator, recommendations, dashboard, live, auth, inventory, transporter, network_map
from app.utils.logging_config import configure_logging, get_logger

configure_logging()
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting %s (env=%s)", settings.APP_NAME, settings.ENV)
    init_db()
    logger.info("Database ready at %s", settings.DATABASE_URL)
    
    # Idempotently ensure demo companies, accounts, baseline models and records exist
    try:
        db = SessionLocal()
        seed_result = ensure_demo_accounts_seeded(db)
        if seed_result.get("status") == "error":
            logger.error("Startup seeder encountered an error: %s", seed_result.get("message"))
        else:
            logger.info("Demo accounts startup verification: %s", seed_result)
        db.close()
    except Exception as exc:
        logger.exception("Could not seed demo accounts during startup: %s", exc)

    yield


app = FastAPI(
    title=settings.APP_NAME,
    description=(
        "Multi-company supply chain intelligence platform: demand forecasting, "
        "shipment delay prediction, inventory risk, anomaly detection, what-if "
        "simulation, and AI recommendations - built on real, company-uploaded data."
    ),
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.FRONTEND_ORIGINS,
    allow_origin_regex=settings.FRONTEND_ORIGIN_REGEX,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    logger.exception("Unhandled exception on %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error. Please check server logs for details."},
    )

app.include_router(health.router)
app.include_router(auth.router, prefix="/api/v1/auth", tags=["Auth"])
app.include_router(companies.router)
app.include_router(demo.router)
app.include_router(upload.router)
app.include_router(demand.router)
app.include_router(models.router)
app.include_router(shipments.router)
app.include_router(intelligence.router)
app.include_router(simulator.router)
app.include_router(recommendations.router)
app.include_router(dashboard.router)
app.include_router(live.router)
app.include_router(inventory.router)
app.include_router(transporter.router, prefix="/api/v1")
app.include_router(transporter.router, prefix="/api")
app.include_router(network_map.router, prefix="/api")
