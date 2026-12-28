"""AutoWork AI — FastAPI Application Entrypoint."""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api import routes_applications, routes_chat, routes_jobs, routes_resumes, routes_system
from app.core.config import get_settings
from app.core.database import SessionLocal, init_db
from app.core.logging import logger
from app.services.bootstrap import bootstrap_database
from app.services.scheduler import start_scheduler, stop_scheduler

settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings.ensure_dirs()
    init_db()
    db = SessionLocal()
    try:
        bootstrap_database(db)
    finally:
        db.close()
    if settings.SCHEDULER_ENABLED:
        start_scheduler()
    logger.info("AutoWork AI backend started (env=%s).", settings.APP_ENV)
    yield
    stop_scheduler()
    logger.info("AutoWork AI backend stopped.")


app = FastAPI(
    title="AutoWork AI API",
    description="Autonomous Remote Work & Freelancing Agent powered by Ollama & Playwright.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Log unexpected server failures and notify the user (in-app + email if SMTP enabled)."""
    logger.exception("Unhandled error on %s %s: %s", request.method, request.url.path, exc)
    db = SessionLocal()
    try:
        from app.services.notification_service import notify_issue
        notify_issue(
            db,
            title=f"Server Error on {request.method} {request.url.path}",
            details=f"{type(exc).__name__}: {str(exc)[:400]}",
            category="server_error",
            link="/logs",
        )
    except Exception:
        pass
    finally:
        db.close()
    return JSONResponse(status_code=500, content={"detail": "Internal server error. Alert recorded in Notifications."})


@app.get("/health", tags=["Health"])
def health_check():
    return {"status": "ok", "service": "AutoWork AI", "environment": settings.APP_ENV}


app.include_router(routes_system.router)
app.include_router(routes_resumes.router)
app.include_router(routes_jobs.router)
app.include_router(routes_applications.router)
app.include_router(routes_chat.router)

# Serve built React dashboard if present (frontend/dist), OR fallback to built-in zero-Node UI (app/static)
FRONTEND_DIST = Path(__file__).resolve().parents[3] / "frontend" / "dist"
STATIC_FALLBACK = Path(__file__).resolve().parent / "static"

if FRONTEND_DIST.exists() and (FRONTEND_DIST / "index.html").exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_spa(full_path: str):
        if full_path.startswith("api/"):
            return {"detail": "Not found"}
        candidate = FRONTEND_DIST / full_path
        if candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(FRONTEND_DIST / "index.html")
elif STATIC_FALLBACK.exists() and (STATIC_FALLBACK / "index.html").exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_FALLBACK)), name="static")

    @app.get("/", include_in_schema=False)
    def serve_builtin_dashboard():
        return FileResponse(
            STATIC_FALLBACK / "index.html",
            headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
        )
