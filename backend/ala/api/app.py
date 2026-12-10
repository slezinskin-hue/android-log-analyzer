"""FastAPI application factory."""

from __future__ import annotations

from fastapi import FastAPI

from ala import __version__


def create_app() -> FastAPI:
    app = FastAPI(title="Android Log Analyzer", version=__version__)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    return app
