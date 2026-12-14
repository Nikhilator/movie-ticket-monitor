"""Environment-backed configuration for the local monitor."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _load_dotenv(path: Path) -> None:
    """Load simple KEY=VALUE lines without overriding real environment variables."""

    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


def _int_env(name: str, default: int, minimum: int = 0) -> int:
    value = os.getenv(name)
    if value is None or value == "":
        return default
    try:
        parsed = int(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc
    if parsed < minimum:
        raise ValueError(f"{name} must be >= {minimum}")
    return parsed


def _float_env(name: str, default: float, minimum: float = 0.0) -> float:
    value = os.getenv(name)
    if value is None or value == "":
        return default
    try:
        parsed = float(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be a number") from exc
    if parsed < minimum:
        raise ValueError(f"{name} must be >= {minimum}")
    return parsed


@dataclass(frozen=True)
class Settings:
    host: str
    port: int
    database_path: Path
    poll_interval_seconds: int
    poll_jitter_seconds: int
    snapshot_retention_days: int
    request_timeout_seconds: float
    log_level: str
    ntfy_server_url: str
    ntfy_topic: str
    ntfy_access_token: str
    bms_user_agent: str
    bms_cookie: str
    district_user_agent: str
    district_cookie: str
    public_base_url: str

    @classmethod
    def from_env(cls, env_file: str | Path | None = None) -> "Settings":
        root = Path.cwd()
        _load_dotenv(Path(env_file) if env_file else root / ".env")
        database = Path(os.getenv("DATABASE_PATH", "./data/ticket-monitor.db")).expanduser()
        if not database.is_absolute():
            database = (root / database).resolve()
        server_url = os.getenv("NTFY_SERVER_URL", "https://ntfy.sh").rstrip("/")
        if not server_url.startswith(("http://", "https://")):
            raise ValueError("NTFY_SERVER_URL must start with http:// or https://")
        return cls(
            host=os.getenv("HOST", "0.0.0.0"),
            port=_int_env("PORT", 8000, 1),
            database_path=database,
            poll_interval_seconds=_int_env("POLL_INTERVAL_SECONDS", 120, 5),
            poll_jitter_seconds=_int_env("POLL_JITTER_SECONDS", 15, 0),
            snapshot_retention_days=_int_env("SNAPSHOT_RETENTION_DAYS", 7, 1),
            request_timeout_seconds=_float_env("REQUEST_TIMEOUT_SECONDS", 20.0, 1.0),
            log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
            ntfy_server_url=server_url,
            ntfy_topic=os.getenv("NTFY_TOPIC", "").strip(),
            ntfy_access_token=os.getenv("NTFY_ACCESS_TOKEN", "").strip(),
            bms_user_agent=os.getenv("BMS_USER_AGENT", "").strip(),
            bms_cookie=os.getenv("BMS_COOKIE", "").strip(),
            district_user_agent=os.getenv("DISTRICT_USER_AGENT", "").strip(),
            district_cookie=os.getenv("DISTRICT_COOKIE", "").strip(),
            public_base_url=os.getenv("PUBLIC_BASE_URL", "http://127.0.0.1:8000").rstrip("/"),
        )
