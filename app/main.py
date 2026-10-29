from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routers import auth, document_reviews, documents, employees, health, identity, intake, inbound_messages, invoices, vendors
from app.api.routers.intake import IntakeBodyLimit
from app.api.routers import intake_workflow
from app.core.config import get_settings

settings = get_settings()

@asynccontextmanager
async def lifespan(application):
    from app.storage.configuration import load_storage_settings
    from app.storage.dependencies import get_document_storage
    config = load_storage_settings(get_settings().app_environment)
    if config.backend == "s3":
        get_document_storage()  # Verify private provider configuration at startup.
    try:yield
    finally:
        from app.storage.dependencies import get_document_storage
        if get_document_storage.cache_info().currsize:
            storage=get_document_storage()
            if hasattr(storage,'close'):storage.close()
            get_document_storage.cache_clear()


app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)
app.add_middleware(IntakeBodyLimit)
app.add_middleware(document_reviews.ReviewResponsePrivacy)
app.add_middleware(intake_workflow.IntakeWorkflowPrivacy)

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
app.include_router(intake_workflow.router, prefix="/api/v1")
app.include_router(inbound_messages.router, prefix="/api/v1")
app.include_router(documents.router, prefix="/api/v1")
app.include_router(document_reviews.router, prefix="/api/v1")

app.include_router(employees.router, prefix="/api/v1")
