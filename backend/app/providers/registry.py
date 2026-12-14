"""Provider factory."""

from __future__ import annotations

from ..config import Settings
from ..models import ProviderError
from .bookmyshow import BookMyShowProvider
from .district import DistrictProvider


def providers(settings: Settings) -> dict[str, object]:
    return {
        "bookmyshow": BookMyShowProvider(
            user_agent=settings.bms_user_agent, cookie=settings.bms_cookie, timeout=settings.request_timeout_seconds
        ),
        "district": DistrictProvider(
            user_agent=settings.district_user_agent,
            cookie=settings.district_cookie,
            timeout=settings.request_timeout_seconds,
        ),
    }


def get_provider(platform: str, settings: Settings):
    provider = providers(settings).get(platform)
    if provider is None:
        raise ProviderError("unsupported_platform", f"Unsupported platform: {platform}")
    return provider
