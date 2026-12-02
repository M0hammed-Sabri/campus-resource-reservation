from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.database import init_db
from app.routers import auth, bookings, dev, resources, users


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description=(
        "REST API for reserving university labs, study rooms, and equipment "
        "with time-clash validation, QR/status check-in, and no-show strike enforcement."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(resources.router)
app.include_router(bookings.router)
app.include_router(users.router)
if settings.enable_dev_tools:
    app.include_router(dev.router)


@app.get("/health", tags=["Health"])
def health_check() -> dict[str, str | bool]:
    """Simple liveness endpoint exposing whether dev tools are active."""
    return {"status": "ok", "dev_tools": settings.enable_dev_tools}
