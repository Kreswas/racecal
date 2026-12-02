from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from racecal import pipeline
from racecal.adapters import gtwce
from racecal.adapters.base import Context
from racecal.circuits import CircuitRegistry
from racecal.models import SessionType

ROOT = Path(__file__).resolve().parent.parent
NOW = datetime(2026, 12, 2, 20, 0, tzinfo=timezone.utc)


def card(path, name, texts, start, end, broken=False):
    s = "".join(f'<span class="calendar__date-{k}">{v}</span>' for k, v in (("number", start[0]), ("month", start[1]), ("year", start[2])))
    e = "".join(f'<span class="calendar__date-{k}">{v}</span>' for k, v in (("number", end[0]), ("month", end[1]), ("year", end[2])))
    t = "".join(f'<span class="calendar__race-text">{x}</span>' for x in texts)
    head = (f'<li class="calendar__list-item"><div class="calendar__summary"><div class="calendar__date">'
            f'<div class="calendar__date-start">{s}</div><div class="calendar__date-end">{e}</div></div>'
            f'<div class="calendar__details"><h3 class="calendar__race-header">{name}</h3>{t}</div></div>'
            f'<div class="calendar__footer"><ul><li class="calendar__footer-list-item"><a href="{path}">Event Info</a></li></ul>')
    return head if broken else head + "</div></li>"   # the real 2026 test-day card lacks its closing tags


def calendar(year, cards):
    return f"<html><head><title>Calendar {year} | GT World Challenge Europe</title></head><body><ul>{''.join(cards)}</ul></body></html>"


def timetable(days):
    tables = "".join(
        f'<table class="timetable__table"><caption>{cap}</caption><thead><tr><th>Session</th><th>Local Time</th><th>GMT</th></tr></thead>'
        f'<tbody>{"".join(f"<tr><td>{n}</td><td>{l}</td><td>{g}</td></tr>" for n, l, g in rows)}</tbody></table>'
        for cap, rows in days)
    history = '<table class="track-history__table"><tbody><tr><td>June 2025</td><td>x</td></tr></tbody></table>'
    return f"<html><body>{tables}{history}</body></html>"


CAL_2026 = calendar(2026, [
    card("/event/244/official-test-days", "Official Test Days - Prologue", ["Test Day"], ("08", "APR", "2026"), ("09", "APR", "2026"), broken=True),
    card("/event/246/circuit-paul-ricard", "Circuit Paul Ricard", ["Round 1", "GT World Challenge Europe Endurance Cup"], ("10", "APR", "2026"), ("12", "APR", "2026")),
    card("/event/247/brands-hatch", "Brands Hatch", ["Round 2", "GT World Challenge Europe Sprint Cup"], ("02", "MAY", "2026"), ("03", "MAY", "2026")),
    card("/event/249/crowdstrike-24-hours-of-spa", "CrowdStrike 24 Hours of Spa", ["Round 4", "GT World Challenge Europe Endurance Cup"], ("23", "JUN", "2026"), ("28", "JUN", "2026")),
])
PAGES_2026 = {
    "/event/246/circuit-paul-ricard": timetable([
        ("Friday, 10 April", [("Bronze Test", "09:00", "07:00"), ("Free Practice 1", "14:25", "12:25"), ("Free Practice 2", "19:25", "17:25")]),
        ("Saturday, 11 April", [("Qualifying 1", "12:05", "10:05"), ("Qualifying 2", "12:30", "10:30"),
                                ("Qualifying 3", "12:55", "10:55"), ("Main Race", "18:00", "16:00")])]),
    "/event/247/brands-hatch": timetable([
        ("Saturday, 2 May", [("Free Practice 1", "09:35", "08:35"), ("Free Practice 2", "12:00", "11:00"),
                             ("Qualifying 1", "16:40", "15:40"), ("Qualifying 2", "17:05", "16:05")]),
        ("Sunday, 3 May", [("Pit Walk", "09:05", "08:05"), ("Race 1", "11:15", "10:15"), ("Race 2", "15:45", "14:45")])]),
    "/event/249/crowdstrike-24-hours-of-spa": timetable([
        ("Tuesday, 23 June", [("Official Paid Test Session 1", "14:40", "12:40")]),
        ("Wednesday, 24 June", [("Spa Parade", "18:00", "16:00")]),
        ("Thursday, 25 June", [("Free Practice 1", "10:10", "08:10"), ("Qualifying 1", "19:45", "17:45"),
                               ("Qualifying 4", "21:05", "19:05"), ("Qualifying Combined", "22:40", "20:40"),
                               ("Night Practice", "22:55", "20:55"), ("Pit Walk", "23:35", "21:35")]),
        ("Friday, 26 June", [("Superpole", "15:05", "13:05"), ("Pit Walk", "18:10", "16:10"), ("Warm-up", "19:20", "17:20")]),
        ("Saturday, 27 June", [("Main Race", "16:30", "14:30"), ("Main Race after 0.5 h", "17:00", "15:00")])]),
}
CAL_2027 = calendar(2027, [
    card("/event/258/crowdstrike-24-hours-of-spa", "24 Hours of Spa", ["Round 4", "Endurance Cup"], ("24", "JUN", "2027"), ("27", "JUN", "2027")),
])


@pytest.fixture
def ctx(monkeypatch):
    monkeypatch.setattr(gtwce._time, "sleep", lambda s: None)
    c = Context(root=ROOT, circuits=CircuitRegistry.load(ROOT / "sources" / "circuits.yaml"), now=NOW)

    def handler(req):
        if req.url.path == "/calendar":
            sid = req.url.params["filter_season_id"]
            return httpx.Response(200, text={"26": CAL_2026, "27": CAL_2027}.get(sid, CAL_2027))
        return httpx.Response(200, text=PAGES_2026.get(req.url.path, timetable([])))

    c._client = httpx.Client(transport=httpx.MockTransport(handler))
    yield c
    c.close()


def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


def test_calendar_skips_test_days():
    cards = gtwce.parse_calendar(CAL_2026, 2026)
    assert [(c.round, c.slug, c.cup) for c in cards] == [
        (1, "circuit-paul-ricard", "endurance"), (2, "brands-hatch", "sprint"), (4, "crowdstrike-24-hours-of-spa", "endurance")]


def test_unknown_season_falls_back_and_is_rejected():
    assert gtwce.parse_calendar(CAL_2027, 2028) == []


def test_2026(ctx):
    ricard, brands, spa = pipeline.run("gtwce", 2026, ctx).events

    assert ricard.circuit.id == "paul_ricard" and "endurance-cup" in ricard.tags
    race = ricard.sessions[-1]
    assert race.name == "Main Race" and race.startUtc == utc(2026, 4, 11, 16, 0)
    assert race.endUtc - race.startUtc == timedelta(hours=6)
    assert "Bronze Test" not in [s.name for s in ricard.sessions]

    assert [s.name for s in brands.sessions][-2:] == ["Race 1", "Race 2"]
    assert all(r.endUtc - r.startUtc == timedelta(hours=1) for r in brands.sessions if r.type == SessionType.race)
    assert brands.sessions[-1].startUtc == utc(2026, 5, 3, 14, 45)      # GMT column, UK summer time
    assert "Pit Walk" not in [s.name for s in brands.sessions]

    assert spa.is_special and spa.circuit.id == "spa" and spa.round == 4
    names = [s.name for s in spa.sessions]
    assert names == ["Free Practice 1", "Qualifying 1", "Qualifying 4", "Qualifying Combined",
                     "Night Practice", "Superpole", "Warm-up", "Main Race"]
    assert spa.sessions[-1].endUtc - spa.sessions[-1].startUtc == timedelta(hours=24)


def test_2027_without_timetable(ctx):
    (spa,) = pipeline.run("gtwce", 2027, ctx).events
    assert spa.name == "24 Hours of Spa" and spa.is_special
    assert [s.name for s in spa.sessions] == ["Race weekend"] and not spa.sessions[0].timeConfirmed
    assert spa.sessions[0].endUtc.date().isoformat() == "2027-06-27"
