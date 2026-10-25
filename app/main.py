from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routers import auth, employees, health, identity, intake, invoices, vendors
from app.api.routers.intake import IntakeBodyLimit
from app.core.config import get_settings

settings = get_settings()

app = FastAPI(title=settings.app_name, version="0.1.0")
app.add_middleware(IntakeBodyLimit)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://localhost:3001",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)

app.include_router(identity.router, prefix="/api/v1")

app.include_router(auth.router, prefix="/api/v1")

app.include_router(vendors.router, prefix="/api/v1")

app.include_router(invoices.router, prefix="/api/v1")
app.include_router(intake.router, prefix="/api/v1")

app.include_router(employees.router, prefix="/api/v1")
