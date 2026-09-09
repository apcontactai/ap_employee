from fastapi import FastAPI

from app.api.routers import health, invoices, vendors
from app.core.config import get_settings

settings = get_settings()
app = FastAPI(title=settings.app_name, version="0.1.0")

app.include_router(health.router)
app.include_router(vendors.router, prefix="/api/v1")
app.include_router(invoices.router, prefix="/api/v1")

