"""Data model shared by adapters, the store and the feeds."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, field_validator, model_validator


class Category(str, Enum):
    open_wheel = "open-wheel"
    endurance = "endurance"
    gt = "gt"
    touring = "touring"
    stock_car = "stock-car"
    specials = "specials"


class SessionType(str, Enum):
    practice = "practice"
    qualifying = "qualifying"
    sprint_qualifying = "sprint-qualifying"
    sprint = "sprint"
    warmup = "warmup"
    race = "race"
    other = "other"


class Status(str, Enum):
    # no "live": the app derives that from start/end
    scheduled = "scheduled"
    delayed = "delayed"
    postponed = "postponed"
    cancelled = "cancelled"
    finished = "finished"


class Series(BaseModel):
    id: str
    name: str
    shortName: str
    category: Category
    color: str
    standingsUrl: Optional[str] = None


class Circuit(BaseModel):
    id: Optional[str] = None  # key in sources/circuits.yaml, when known
    name: str
    city: Optional[str] = None
    country: str
    timezone: str  # IANA, e.g. "Europe/Paris"


def _require_utc(v: datetime) -> datetime:
    if v.tzinfo is None or v.utcoffset() != timezone.utc.utcoffset(None):
        raise ValueError("datetimes must be timezone-aware UTC")
    return v


class Session(BaseModel):
    id: str
    type: SessionType
    name: str
    startUtc: datetime
    endUtc: datetime
    timeConfirmed: bool = True  # False = date known, time TBC
    status: Status = Status.scheduled

    _utc = field_validator("startUtc", "endUtc")(_require_utc)

    @model_validator(mode="after")
    def _end_after_start(self) -> "Session":
        if self.endUtc < self.startUtc:
            raise ValueError(f"{self.id}: endUtc before startUtc")
        return self


class Event(BaseModel):
    id: str
    seriesId: str
    season: int
    round: int
    name: str
    tags: list[str] = Field(default_factory=list)
    circuit: Circuit
    sessions: list[Session]
    updatedAt: datetime

    @property
    def is_special(self) -> bool:
        return "special" in self.tags or self.seriesId == "specials"


class SeasonFile(BaseModel):
    """One file per series per season: data/<season>/<seriesId>.json"""

    seriesId: str
    season: int
    source: str
    generatedAt: datetime
    events: list[Event]


def session_id(series_id: str, season: int, rnd: int, suffix: str) -> str:
    """Also used as the .ics UID, so it has to stay stable."""
    return f"{series_id}-{season}-r{rnd:02d}-{suffix}"
