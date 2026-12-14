"""Convenience entry point: python backend/run.py"""

from __future__ import annotations

import logging

import uvicorn

from backend.app.config import Settings


if __name__ == "__main__":
    settings = Settings.from_env()
    logging.basicConfig(level=getattr(logging, settings.log_level, logging.INFO))
    uvicorn.run("backend.app.main:app", host=settings.host, port=settings.port, reload=False)
