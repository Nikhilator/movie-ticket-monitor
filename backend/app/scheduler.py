"""Single-process background polling scheduler."""

from __future__ import annotations

import asyncio
import logging
import random
import time as time_module
from datetime import timedelta

from .config import Settings
from .db import connect, init_db
from .models import ProviderError
from .notifications import NtfyClient
from .providers.registry import get_provider
from .repositories import ensure_showtime, get_watch, list_watches, set_watch_check_state
from .state import process_snapshot
from .filters import showtime_matches
from .utils import iso_utc, parse_iso, utc_now

LOGGER = logging.getLogger(__name__)


class MonitorScheduler:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        init_db(settings.database_path)
        self.ntfy = NtfyClient(settings)
        self._stop = asyncio.Event()

    def stop(self) -> None:
        self._stop.set()

    def _claim_due(self, watch_id: int) -> bool:
        now = utc_now()
        now_text = iso_utc(now)
        next_time = now + timedelta(seconds=self.settings.poll_interval_seconds)
        if self.settings.poll_jitter_seconds:
            next_time += timedelta(seconds=random.uniform(0, self.settings.poll_jitter_seconds))
        with connect(self.settings.database_path) as db:
            row = db.execute("SELECT enabled, next_check_at FROM watch_items WHERE id=?", (watch_id,)).fetchone()
            if not row or not row["enabled"]:
                return False
            due = parse_iso(row["next_check_at"])
            if due and due > now:
                return False
            db.execute(
                "UPDATE watch_items SET next_check_at=?, last_check_at=?, updated_at=? WHERE id=?",
                (iso_utc(next_time), now_text, now_text, watch_id),
            )
        return True

    def check_watch_item(self, watch_id: int) -> dict:
        started = utc_now()
        if not self._claim_due(watch_id):
            return {"status": "skipped", "watch_item_id": watch_id}
        db = connect(self.settings.database_path)
        try:
            watch = get_watch(db, watch_id)
            if watch is None:
                return {"status": "missing", "watch_item_id": watch_id}
            provider = get_provider(watch["platform"], self.settings)
            showtimes = provider.discover_showtimes(watch["source_url"])
            processed = 0
            events = []
            for showtime in showtimes:
                if not showtime_matches(
                    showtime,
                    watch["start_date"],
                    watch["end_date"],
                    watch["theatres"],
                    watch["screens"],
                    watch["time_start"],
                    watch["time_end"],
                    watch["exact_times"],
                ):
                    continue
                showtime_id, is_new = ensure_showtime(db, watch_id, showtime, iso_utc())
                snapshot = provider.fetch_availability(showtime)
                events.extend(
                    process_snapshot(
                        db,
                        watch=watch,
                        showtime_id=showtime_id,
                        showtime=showtime,
                        snapshot=snapshot,
                        is_new_showtime=is_new,
                        retention_days=self.settings.snapshot_retention_days,
                        notifier=self.ntfy if self.ntfy.configured else None,
                    )
                )
                processed += 1
            status = "CHANGED" if events else "OK"
            message = f"Checked {processed} matching showtime(s); {len(events)} new alert event(s)"
            finished = utc_now()
            set_watch_check_state(
                db,
                watch_id,
                status=status,
                now=iso_utc(finished),
                success=True,
                error=None,
            )
            self._record_run(db, watch_id, started, finished, status, message)
            return {"status": status, "watch_item_id": watch_id, "processed": processed, "events": len(events)}
        except ProviderError as exc:
            finished = utc_now()
            status = "BLOCKED" if exc.code == "blocked" else "ERROR"
            set_watch_check_state(
                db,
                watch_id,
                status=status,
                now=iso_utc(finished),
                success=False,
                error=str(exc),
            )
            self._record_run(db, watch_id, started, finished, status, str(exc), exc.http_status)
            return {"status": status, "watch_item_id": watch_id, "error": str(exc)}
        except Exception as exc:
            LOGGER.exception("Unexpected watch check failure for %s", watch_id)
            finished = utc_now()
            set_watch_check_state(
                db,
                watch_id,
                status="ERROR",
                now=iso_utc(finished),
                success=False,
                error=str(exc),
            )
            self._record_run(db, watch_id, started, finished, "ERROR", str(exc))
            return {"status": "ERROR", "watch_item_id": watch_id, "error": str(exc)}
        finally:
            db.close()

    @staticmethod
    def _record_run(db, watch_id, started, finished, status, message, http_status=None) -> None:
        duration = max(0, int((finished - started).total_seconds() * 1000))
        with db:
            db.execute(
                """
                INSERT INTO check_runs(watch_item_id, started_at, finished_at, status, message, http_status, duration_ms)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (watch_id, iso_utc(started), iso_utc(finished), status, message[:2000], http_status, duration),
            )

    async def run_forever(self) -> None:
        LOGGER.info("Polling scheduler started with %ss interval and %ss jitter", self.settings.poll_interval_seconds, self.settings.poll_jitter_seconds)
        while not self._stop.is_set():
            try:
                with connect(self.settings.database_path) as db:
                    watch_ids = [row["id"] for row in db.execute("SELECT id FROM watch_items WHERE enabled=1")]
                for watch_id in watch_ids:
                    await asyncio.to_thread(self.check_watch_item, watch_id)
            except Exception:
                LOGGER.exception("Scheduler iteration failed")
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=5.0)
            except asyncio.TimeoutError:
                continue
        LOGGER.info("Polling scheduler stopped")
