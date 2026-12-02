"""Season files in data/."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from racecal.models import Event, SeasonFile, Series


def load_series(data_dir: Path) -> dict[str, Series]:
    raw = json.loads((data_dir / "series.json").read_text(encoding="utf-8"))
    return {s["id"]: Series(**s) for s in raw}


def season_path(data_dir: Path, season: int, series_id: str) -> Path:
    return data_dir / str(season) / f"{series_id}.json"


def load_season(path: Path) -> SeasonFile | None:
    if not path.exists():
        return None
    return SeasonFile.model_validate_json(path.read_text(encoding="utf-8"))


def _content(e: Event) -> dict:
    return e.model_dump(mode="json", exclude={"updatedAt"})


def merge_updated_at(new: list[Event], old: SeasonFile | None) -> list[Event]:
    """Keep updatedAt for events whose content didn't change."""
    if old is None:
        return new
    previous = {e.id: e for e in old.events}
    out = []
    for e in new:
        p = previous.get(e.id)
        out.append(e.model_copy(update={"updatedAt": p.updatedAt}) if p and _content(p) == _content(e) else e)
    return out


def write_season(data_dir: Path, series_id: str, season: int, source: str, events: list[Event]) -> tuple[Path, int]:
    """Returns (path, changed count). Doesn't touch the file if nothing changed."""
    path = season_path(data_dir, season, series_id)
    old = load_season(path)
    events = merge_updated_at(events, old)
    old_stamps = {o.id: o.updatedAt for o in old.events} if old else {}
    changed = sum(1 for e in events if old_stamps.get(e.id) != e.updatedAt)
    removed = len(set(old_stamps) - {e.id for e in events})
    if old is not None and changed == 0 and removed == 0 and old.source == source:
        return path, 0
    sf = SeasonFile(seriesId=series_id, season=season, source=source,
                    generatedAt=datetime.now(timezone.utc), events=events)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(sf.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return path, changed + removed
