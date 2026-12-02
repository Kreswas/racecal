"""Sources per series, in priority order (first one with data wins), plus overrides."""

from __future__ import annotations

from datetime import timedelta
from types import ModuleType
from zoneinfo import ZoneInfo

import yaml

from racecal.adapters import dtm, f1, f1calendar, gtwce, manual, nascar, wec
from racecal.adapters.base import Context, Result
from racecal.models import Event, Status

SOURCES: dict[str, list[ModuleType]] = {
    "f1": [f1, manual],
    "f2": [f1calendar, manual],
    "f3": [f1calendar, manual],
    "supercup": [manual],
    "indycar": [manual],
    "wec": [wec, manual],
    "imsa": [manual],
    "gtwce": [gtwce, manual],
    "dtm": [dtm, manual],
    "supercars": [manual],
    "nascar-cup": [nascar, manual],
    "specials": [manual],
}


def run(series_id: str, season: int, ctx: Context) -> Result | None:
    for adapter in SOURCES[series_id]:
        result = adapter.load(series_id, season, ctx)
        if result:
            result.events = apply_overrides(series_id, season, result.events, ctx)
            return result
    return None


def apply_overrides(series_id: str, season: int, events: list[Event], ctx: Context) -> list[Event]:
    """Apply sources/overrides/<season>.yaml.

        events:
          wec-2027-r04: {tags: [special]}
        sessions:
          f2-2027-r06-sprint: {start: "2027-07-10 10:15", duration: 45m}  # local time
          f2-2027-r09-feature: {status: cancelled}
    """
    path = ctx.sources_dir / "overrides" / f"{season}.yaml"
    if not path.exists():
        return events
    doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    prefix = f"{series_id}-{season}-"
    ev_over = {k: v for k, v in (doc.get("events") or {}).items() if k.startswith(prefix)}
    se_over = {k: v for k, v in (doc.get("sessions") or {}).items() if k.startswith(prefix)}
    used: set[str] = set()

    out = []
    for e in events:
        upd = {}
        if e.id in ev_over:
            used.add(e.id)
            o = ev_over[e.id]
            if "tags" in o:
                upd["tags"] = sorted(set(e.tags) | set(o["tags"]))
            if "name" in o:
                upd["name"] = o["name"]
        sessions = []
        tz = ZoneInfo(e.circuit.timezone)
        for s in e.sessions:
            if s.id in se_over:
                used.add(s.id)
                o = se_over[s.id]
                su = {}
                if "start" in o:
                    start = manual.parse_local(o["start"], tz)
                    length = manual.parse_duration(o["duration"]) if "duration" in o else (s.endUtc - s.startUtc)
                    su.update(startUtc=start, endUtc=start + max(length, timedelta(0)), timeConfirmed=True)
                if "status" in o:
                    su["status"] = Status(o["status"])
                s = s.model_copy(update=su)
            sessions.append(s)
        upd["sessions"] = sorted(sessions, key=lambda s: s.startUtc)
        out.append(e.model_copy(update=upd))

    for unused in (set(ev_over) | set(se_over)) - used:
        ctx.warn(f"override '{unused}' in {path.name} matched nothing (round numbers changed?)")
    return out
