"""FastAPI application entry point.

`uvicorn omni.main:app --reload`
"""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from omni.config import settings
from omni.api import tenancy_router, files_router, audit_router, qa_router

app = FastAPI(
    title="Omni API",
    version="0.1.0-skeleton",
    description="Multi-tenant enterprise knowledge platform — Phase 1 skeleton.",
)

# CORS — restrict in production
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if settings.is_dev else [],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(tenancy_router.router)
app.include_router(files_router.router)
app.include_router(audit_router.router)
app.include_router(qa_router.router)


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "version": "0.1.0-skeleton", "env": settings.ENV}
