"""Typed request, provider, and state-diff models."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Platform = Literal["bookmyshow", "district"]


class WatchItemFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platform: Platform
    source_url: str = Field(min_length=12, max_length=4096)
    label: str = Field(default="", max_length=200)
    start_date: date
    end_date: date
    theatres: list[str] = Field(default_factory=list, max_length=100)
    screens: list[str] = Field(default_factory=list, max_length=50)
    time_start: time | None = None
    time_end: time | None = None
    exact_times: list[time] = Field(default_factory=list, max_length=50)
    rows: str = Field(default="", max_length=200)
    seat_min: int | None = Field(default=None, ge=1, le=1000)
    seat_max: int | None = Field(default=None, ge=1, le=1000)
    min_consecutive: int = Field(default=1, ge=1, le=100)
    enabled: bool = True

    @field_validator("source_url")
    @classmethod
    def source_url_is_http(cls, value: str) -> str:
        if not value.startswith(("https://", "http://")):
            raise ValueError("source_url must use http:// or https://")
        return value.strip()

    @field_validator("theatres", "screens")
    @classmethod
    def clean_strings(cls, value: list[str]) -> list[str]:
        return [item.strip() for item in value if item.strip()]

    @model_validator(mode="after")
    def validate_ranges(self) -> "WatchItemFields":
        if self.end_date < self.start_date:
            raise ValueError("end_date must not be before start_date")
        if self.seat_min is not None and self.seat_max is not None and self.seat_max < self.seat_min:
            raise ValueError("seat_max must not be smaller than seat_min")
        if self.time_start and self.time_end and self.time_end < self.time_start:
            raise ValueError("time_end must not be earlier than time_start")
        return self


class WatchItemCreate(WatchItemFields):
    pass


class WatchItemUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_url: str | None = Field(default=None, min_length=12, max_length=4096)
    label: str | None = Field(default=None, max_length=200)
    start_date: date | None = None
    end_date: date | None = None
    theatres: list[str] | None = Field(default=None, max_length=100)
    screens: list[str] | None = Field(default=None, max_length=50)
    time_start: time | None = None
    time_end: time | None = None
    exact_times: list[time] | None = Field(default=None, max_length=50)
    rows: str | None = Field(default=None, max_length=200)
    seat_min: int | None = Field(default=None, ge=1, le=1000)
    seat_max: int | None = Field(default=None, ge=1, le=1000)
    min_consecutive: int | None = Field(default=None, ge=1, le=100)
    enabled: bool | None = None

    @field_validator("source_url")
    @classmethod
    def source_url_is_http(cls, value: str | None) -> str | None:
        if value is not None and not value.startswith(("https://", "http://")):
            raise ValueError("source_url must use http:// or https://")
        return value


class WatchItemResponse(BaseModel):
    id: int
    platform: Platform
    source_url: str
    normalized_url: str
    label: str
    enabled: bool
    start_date: date
    end_date: date
    theatres: list[str]
    screens: list[str]
    time_start: time | None
    time_end: time | None
    exact_times: list[time]
    rows: str
    seat_min: int | None
    seat_max: int | None
    min_consecutive: int
    status: str
    last_check_at: str | None
    last_success_at: str | None
    last_detected_change: str | None
    last_error: str | None
    next_check_at: str | None
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class Showtime:
    provider_show_id: str
    movie_title: str
    theatre_name: str
    theatre_id: str
    screen_name: str
    show_date: date
    show_time: time
    booking_url: str
    fallback_url: str
    deep_link: str | None = None
    available_hint: bool = False
    source_payload: dict[str, Any] = field(default_factory=dict)

    @property
    def key(self) -> str:
        return "|".join(
            [
                self.provider_show_id,
                self.theatre_id or self.theatre_name.casefold(),
                self.show_date.isoformat(),
                self.show_time.isoformat(timespec="minutes"),
            ]
        )


@dataclass(frozen=True)
class AvailabilitySnapshot:
    rows: dict[str, list[int]]
    has_any: bool
    verified: bool = True
    source_url: str = ""
    raw_status: str = "available"

    @property
    def seats(self) -> dict[str, list[int]]:
        return self.rows


@dataclass(frozen=True)
class LinkCandidates:
    direct: str | None
    fallback: str


@dataclass(frozen=True)
class ProviderError(Exception):
    code: str
    message: str
    http_status: int | None = None
    retryable: bool = False

    def __str__(self) -> str:
        return self.message


@dataclass(frozen=True)
class AlertEvent:
    event_type: str
    watch_item_id: int
    showtime_id: int
    movie_title: str
    theatre_name: str
    screen_name: str
    show_date: date
    show_time: time
    new_rows: dict[str, list[int]]
    verified: bool
    booking_url: str
    fallback_url: str
    platform: str
    state_hash: str

