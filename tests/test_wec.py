import json
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from racecal import pipeline
from racecal.adapters import wec
from racecal.adapters.base import Context
from racecal.circuits import CircuitRegistry
from racecal.models import SessionType

ROOT = Path(__file__).resolve().parent.parent
FIX = json.loads((Path(__file__).parent / "fixtures" / "wec_2026_2027.json").read_text(encoding="utf-8"))
NOW = datetime(2026, 12, 2, 20, 0, tzinfo=timezone.utc)


def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


@pytest.fixture
def ctx():
    c = Context(root=ROOT, circuits=CircuitRegistry.load(ROOT / "sources" / "circuits.yaml"), now=NOW)
    yield c
    c.close()


def season(year):
    return {k: v for k, v in FIX.items() if k.endswith(str(year))}


def test_rounds_ordered_by_race_date(ctx):
    events = wec.transform(season(2026), 2026, ctx)
    assert [e.name for e in events] == ["24 Hours of Le Mans", "6 Hours of Fuji", "6 Hours of Barcelona"]
    assert [e.id for e in events] == ["wec-2026-r01", "wec-2026-r02", "wec-2026-r03"]


def test_le_mans(ctx):
    lm = wec.transform(season(2026), 2026, ctx)[0]
    assert lm.circuit.id == "le_mans" and lm.is_special
    race = next(s for s in lm.sessions if s.type == SessionType.race)
    assert race.startUtc == utc(2026, 6, 13, 14, 0)
    assert race.endUtc - race.startUtc == timedelta(hours=24)
    names = [s.name for s in lm.sessions]
    assert "Hyperpole 2 (HYPERCAR)" in names and "Warm-up" in names and "Free Practice 4" in names
    assert len(lm.sessions) == 12 and all(s.timeConfirmed for s in lm.sessions)


def test_offset_is_ignored_and_track_time_used(ctx):
    fuji = wec.transform(season(2026), 2026, ctx)[1]
    race = next(s for s in fuji.sessions if s.type == SessionType.race)
    assert race.startUtc == utc(2026, 9, 27, 2, 0)   # 11:00 in Japan, not 11:00 Paris


def test_class_split_practice(ctx):
    bcn = wec.transform(season(2026), 2026, ctx)[2]
    ids = [s.id for s in bcn.sessions]
    assert "wec-2026-r03-free-practice-3-lmgt3" in ids and "wec-2026-r03-free-practice-3-hypercar" in ids
    assert bcn.circuit.id == "catalunya"


def test_placeholders_2027(ctx):
    events = wec.transform(season(2027), 2027, ctx)
    qatar, imola, fuji = events
    assert qatar.name == "Qatar 1812km"
    q_race = next(s for s in qatar.sessions if s.type == SessionType.race)
    assert q_race.endUtc - q_race.startUtc == timedelta(hours=10)
    assert q_race.startUtc == utc(2027, 3, 27, 10, 0)          # 13:00 in Qatar (UTC+3)

    assert [s.name for s in imola.sessions] == ["Practice & qualifying", "Race"]
    block = imola.sessions[0]
    assert not block.timeConfirmed and block.startUtc.date().isoformat() == "2027-04-09"
    assert block.endUtc.date().isoformat() == "2027-04-10"

    assert [s.name for s in fuji.sessions] == ["Race weekend"]   # 12:00 everywhere = placeholder
    assert fuji.sessions[0].endUtc.date().isoformat() == "2027-09-26"


def test_season_slugs_filter_year_and_tests():
    html = ('<a href="/en/race/6-hours-of-imola-2027">x</a><a href="/en/race/official-prologue-imola-2026">'
            '<a href="/en/race/6-hours-of-imola-2026"><a href="/en/race/6-hours-of-imola-2026">')
    assert wec.season_slugs(html, 2026) == ["6-hours-of-imola-2026"]


def test_load_end_to_end(ctx, monkeypatch):
    monkeypatch.setattr(wec._time, "sleep", lambda s: None)
    pages = {"6-hours-of-fuji-2026": FIX["6-hours-of-fuji-2026"]}

    def handler(req):
        if req.url.path == "/en/season/2026":
            return httpx.Response(200, text='<a href="/en/race/6-hours-of-fuji-2026">Fuji</a>')
        slug = req.url.path.rsplit("/", 1)[-1]
        ld = json.dumps({"@type": "SportsEvent", **pages[slug]})
        return httpx.Response(200, text=f'<html><script type="application/ld+json">{ld}</script></html>')

    ctx._client = httpx.Client(transport=httpx.MockTransport(handler))
    result = pipeline.run("wec", 2026, ctx)
    assert result.source.startswith("fiawec.com") and len(result.events) == 1


def test_same_clock_on_different_days_is_real(ctx):
    monza = {"6-hours-of-monza-2026": {"name": "WEC 6 Hours of Monza 2026", "location": {"name": "Monza"}, "subEvent": [
        {"name": "Free Practice 1 - 6 Hours of Monza", "startDate": "2026-11-06T10:30:00+01:00"},
        {"name": "Free Practice 3 - 6 Hours of Monza", "startDate": "2026-11-07T10:30:00+01:00"},
        {"name": "Race - 6 Hours of Monza", "startDate": "2026-11-08T11:00:00+01:00"}]}}
    e = wec.transform(monza, 2026, ctx)[0]
    assert len(e.sessions) == 3 and all(s.timeConfirmed for s in e.sessions)
