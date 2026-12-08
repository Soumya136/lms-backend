from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
import logging

from app.core.config import settings
from app.core.storage import StorageError
from app.domain.auth.routes import router as auth_router
from app.domain.courses.routes import router as courses_router

logger = logging.getLogger(__name__)

app = FastAPI(
    title=settings.PROJECT_NAME,
    openapi_url=f"{settings.API_V1_STR}/openapi.json"
)

# Standard CORS setup for Next.js integration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.exception_handler(StorageError)
async def storage_error_handler(request: Request, exc: StorageError):
    logger.error("Storage error: %s", exc)
    return JSONResponse(status_code=502, content={"detail": "File storage service error. Please try again."})


@app.get("/health")
async def health_check():
    return {"status": "ok", "db_connected": True}

# Mount authentication routes
app.include_router(auth_router, prefix=f"{settings.API_V1_STR}/auth", tags=["Authentication"])

app.include_router(courses_router, prefix=settings.API_V1_STR)