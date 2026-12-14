from datetime import date

import asyncio

import httpx

from backend.app.config import Settings
from backend.app.main import create_app


def test_watchlist_survives_api_round_trip(tmp_path):
    settings = Settings(
        host="127.0.0.1", port=8000, database_path=tmp_path / "api.db", poll_interval_seconds=120,
        poll_jitter_seconds=15, snapshot_retention_days=7, request_timeout_seconds=3, log_level="INFO",
        ntfy_server_url="http://127.0.0.1:9", ntfy_topic="", ntfy_access_token="", bms_user_agent="",
        bms_cookie="", district_user_agent="", district_cookie="", public_base_url="http://127.0.0.1:8000",
    )
    app = create_app(settings, start_scheduler=False)
    async def exercise():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post("/api/watch-items", json={
            "platform": "bookmyshow",
            "source_url": "https://in.bookmyshow.com/movies/example/movies/ET1",
            "label": "API test",
            "start_date": "2026-12-15",
            "end_date": "2026-12-17",
            "rows": "B-F",
            "min_consecutive": 2,
            })
            assert response.status_code == 201, response.text
            item = response.json()
            assert item["label"] == "API test"
            assert item["start_date"] == "2026-12-15"
            assert (await client.get("/api/watch-items")).json()[0]["id"] == item["id"]
            assert (await client.get("/api/health")).json()["timezone"] == "Asia/Kolkata"

    asyncio.run(exercise())
