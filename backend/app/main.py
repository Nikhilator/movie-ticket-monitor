"""FastAPI entry point for the local movie ticket monitor."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import Settings
from .db import connect, init_db
from .notifications import NtfyClient, companion_uri
from .providers.registry import get_provider
from .repositories import (
    create_watch,
    delete_watch,
    get_watch,
    list_alerts,
    list_check_runs,
    list_showtimes,
    list_watches,
    update_watch,
)
from .scheduler import MonitorScheduler
from .utils import ist_text, json_dumps, utc_now
from .models import ProviderError, WatchItemCreate, WatchItemResponse, WatchItemUpdate

LOGGER = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).parent / "static"


def _response_watch(watch: dict) -> dict:
    result = dict(watch)
    for field in ("last_check_at", "last_success_at", "last_detected_change", "next_check_at", "created_at", "updated_at"):
        if result.get(field):
            result[field] = ist_text(result[field], include_seconds=True)
    return result


def create_app(settings: Settings | None = None, *, start_scheduler: bool = True) -> FastAPI:
    app_settings = settings or Settings.from_env()
    init_db(app_settings.database_path)
    scheduler = MonitorScheduler(app_settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if not start_scheduler:
            yield
            return
        task = asyncio.create_task(scheduler.run_forever())
        app.state.scheduler = scheduler
        try:
            yield
        finally:
            scheduler.stop()
            await task

    app = FastAPI(title="Local Movie Ticket Monitor", version="1.0.0", lifespan=lifespan)
    app.state.settings = app_settings
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/health")
    async def health() -> dict:
        with connect(app_settings.database_path) as db:
            db.execute("SELECT 1").fetchone()
        return {
            "status": "ok",
            "timezone": "Asia/Kolkata",
            "ntfy_configured": bool(app_settings.ntfy_topic),
            "scheduler": "running",
        }

    @app.get("/api/watch-items", response_model=list[WatchItemResponse])
    async def watch_items() -> list[dict]:
        with connect(app_settings.database_path) as db:
            return [_response_watch(item) for item in list_watches(db)]

    @app.post("/api/watch-items", response_model=WatchItemResponse, status_code=201)
    async def add_watch(fields: WatchItemCreate) -> dict:
        try:
            provider = get_provider(fields.platform, app_settings)
            normalized = provider.normalize_url(fields.source_url)
        except ProviderError as exc:
            raise HTTPException(422, str(exc)) from exc
        with connect(app_settings.database_path) as db:
            watch_id = create_watch(db, fields, normalized)
            watch = get_watch(db, watch_id)
        return _response_watch(watch)

    @app.get("/api/watch-items/{watch_id}", response_model=WatchItemResponse)
    async def read_watch(watch_id: int) -> dict:
        with connect(app_settings.database_path) as db:
            watch = get_watch(db, watch_id)
        if watch is None:
            raise HTTPException(404, "Watch item not found")
        return _response_watch(watch)

    @app.patch("/api/watch-items/{watch_id}", response_model=WatchItemResponse)
    async def edit_watch(watch_id: int, values: WatchItemUpdate) -> dict:
        with connect(app_settings.database_path) as db:
            current = get_watch(db, watch_id)
            if current is None:
                raise HTTPException(404, "Watch item not found")
            update_values = values.model_dump(exclude_unset=True)
            if "source_url" in update_values:
                try:
                    provider = get_provider(current["platform"], app_settings)
                    update_values["_normalized_url"] = provider.normalize_url(update_values["source_url"])
                except ProviderError as exc:
                    raise HTTPException(422, str(exc)) from exc
            try:
                updated = update_watch(db, watch_id, update_values)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
        return _response_watch(updated)

    @app.delete("/api/watch-items/{watch_id}", status_code=204, response_model=None)
    async def remove_watch(watch_id: int) -> None:
        with connect(app_settings.database_path) as db:
            if not delete_watch(db, watch_id):
                raise HTTPException(404, "Watch item not found")

    @app.post("/api/watch-items/{watch_id}/check")
    async def check_now(watch_id: int) -> dict:
        with connect(app_settings.database_path) as db:
            if get_watch(db, watch_id) is None:
                raise HTTPException(404, "Watch item not found")
            db.execute("UPDATE watch_items SET next_check_at=? WHERE id=?", (iso_utc(utc_now()), watch_id))
        return await asyncio.to_thread(scheduler.check_watch_item, watch_id)

    @app.post("/api/watch-items/{watch_id}/test-notification")
    async def test_notification(watch_id: int) -> dict:
        with connect(app_settings.database_path) as db:
            watch = get_watch(db, watch_id)
        if watch is None:
            raise HTTPException(404, "Watch item not found")
        ntfy = NtfyClient(app_settings)
        if not ntfy.configured:
            raise HTTPException(400, "NTFY_TOPIC is not configured")
        action = companion_uri(watch["platform"], watch["source_url"], watch["source_url"], watch["label"] or "test")
        title = f"Ticket monitor test — {watch['platform']}"
        message = (
            "This is a test notification from your local movie ticket monitor.\n"
            f"Watch: {watch['label'] or watch['source_url']}\n"
            "No availability state was changed."
        )
        try:
            code, response = await asyncio.to_thread(ntfy.send, title=title, message=message, action_uri=action, tags="test")
        except RuntimeError as exc:
            raise HTTPException(502, str(exc)) from exc
        return {"status": "delivered", "response_code": code, "response": response}

    @app.get("/api/watch-items/{watch_id}/showtimes")
    async def showtimes(watch_id: int) -> list[dict]:
        with connect(app_settings.database_path) as db:
            if get_watch(db, watch_id) is None:
                raise HTTPException(404, "Watch item not found")
            rows = list_showtimes(db, watch_id)
        for row in rows:
            row["checked_at_ist"] = ist_text(row["checked_at"], include_seconds=True)
        return rows

    @app.get("/api/alerts")
    async def alerts(limit: int = Query(default=100, ge=1, le=500)) -> list[dict]:
        with connect(app_settings.database_path) as db:
            rows = list_alerts(db, limit)
        for row in rows:
            row["created_at_ist"] = ist_text(row["created_at"], include_seconds=True)
            row["delivered_at_ist"] = ist_text(row["delivered_at"], include_seconds=True)
        return rows

    @app.get("/api/check-runs")
    async def check_runs(watch_id: int | None = None, limit: int = Query(default=100, ge=1, le=500)) -> list[dict]:
        with connect(app_settings.database_path) as db:
            rows = list_check_runs(db, watch_id, limit)
        for row in rows:
            row["started_at_ist"] = ist_text(row["started_at"], include_seconds=True)
            row["finished_at_ist"] = ist_text(row["finished_at"], include_seconds=True)
        return rows

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    settings = Settings.from_env()
    logging.basicConfig(level=getattr(logging, settings.log_level, logging.INFO))
    uvicorn.run("backend.app.main:app", host=settings.host, port=settings.port, reload=False)
