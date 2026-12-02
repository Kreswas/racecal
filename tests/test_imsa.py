from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from racecal import pipeline
from racecal.adapters import imsa
from racecal.adapters.base import Context
from racecal.circuits import CircuitRegistry
from racecal.models import SessionType

ROOT = Path(__file__).resolve().parent.parent
NOW = datetime(2026, 12, 2, 20, 0, tzinfo=timezone.utc)


def card(slug, name, venue, length, dates):
    span = f"<span><svg></svg> {length} </span>" if length else ""
    return (f'<li><article class="x1"><header><hgroup><h3 class="a">{name}</h3><p class="b"><svg></svg> {venue} </p>'
            f'</hgroup></header><div>{span}<p class="c" aria-label="{dates}"><span>Jan</span></p></div>'
            f'<a href="/events/{slug}?tab=schedule&amp;series=weathertech">SCHEDULE</a>'
            f'<a href="/events/{slug}?tab=watch">WATCH</a></article></li>')


SCHEDULE = "<main><ul>" + "".join([
    card("2027-roar-before-the-rolex-24", "Roar Before The Rolex 24", "Daytona International Speedway, Daytona Beach, FL",
         None, "January 22, 2027 through January 24, 2027"),
    card("2027-sebring-international-raceway", "Mobil 1 Twelve Hours of Sebring", "Sebring International Raceway, Sebring, FL",
         "12 HRS", "March 17, 2027 through March 20, 2027"),
    card("2027-rolex-24-at-daytona", "Rolex 24 At Daytona", "Daytona International Speedway, Daytona Beach, FL",
         "24 HRS", "January 27, 2027 through January 31, 2027"),
    card("2027-detroit-street-circuit", "Chevrolet Detroit Sports Car Classic", "Detroit Street Circuit, Detroit, MI",
         "1 HR 40 MIN", "June 4, 2027 through June 5, 2027"),
]) + "</ul></main>"


def panel(series, rows, hidden=False):
    items = "".join(f'<li><div class="r"><p class="n">{n}</p><time datetime="{d}" class="t"> x </time></div></li>' for n, d in rows)
    return (f'<div id="panel-{series}" data-series-panel data-series-id="{series}"{" hidden" if hidden else ""}>'
            f'<ul><li><ul>{items}</ul></li></ul></div>')


FILTER = '<button data-series-id="weathertech">WEATHERTECH</button>'
DAYTONA = FILTER + panel("weathertech", [
    ("Practice 1", "2027-01-28T14:55:00Z"), ("Qualifying", "2027-01-28T19:10:00Z"),
    ("Practice 2", "2027-01-28T23:15:00Z"), ("Practice 3", "2027-01-29T16:05:00Z"),
    ("Rolex 24 At Daytona", "2027-01-30T18:40:00Z")]) + panel(
    "imsa-michelin-pilot-challenge", [("Race", "2027-01-30T15:00:00Z")], hidden=True)
SEBRING = FILTER + panel("weathertech", [("Coming Soon", "2027-03-20T14:00:00Z")])
DETROIT = FILTER + panel("weathertech", [])


@pytest.fixture
def ctx():
    c = Context(root=ROOT, circuits=CircuitRegistry.load(ROOT / "sources" / "circuits.yaml"), now=NOW)
    yield c
    c.close()


def run(ctx, monkeypatch):
    monkeypatch.setattr(imsa._time, "sleep", lambda s: None)
    pages = {"2027-rolex-24-at-daytona": DAYTONA, "2027-sebring-international-raceway": SEBRING,
             "2027-detroit-street-circuit": DETROIT}

    def handler(req):
        if req.url.path == "/2027/schedule":
            return httpx.Response(200, text=SCHEDULE)
        if req.url.path == "/2026/schedule":
            return httpx.Response(404)
        assert req.url.params["series"] == "weathertech"
        return httpx.Response(200, text=pages[req.url.path.rsplit("/", 1)[-1]])

    ctx._client = httpx.Client(transport=httpx.MockTransport(handler))
    return pipeline.run("imsa", 2027, ctx)


def test_schedule_cards():
    cards = imsa.parse_schedule(SCHEDULE, 2027)
    assert [c.slug for c in cards] == ["2027-sebring-international-raceway", "2027-rolex-24-at-daytona",
                                       "2027-detroit-street-circuit"]   # Roar skipped
    sebring, daytona, detroit = cards
    assert sebring.venue == "Sebring International Raceway" and sebring.length == timedelta(hours=12)
    assert detroit.length == timedelta(hours=1, minutes=40)
    assert (daytona.first.isoformat(), daytona.last.isoformat()) == ("2027-01-27", "2027-01-31")


def test_only_the_weathertech_panel_is_read():
    rows = imsa.parse_sessions(DAYTONA)
    assert len(rows) == 5 and rows[-1] == ("Rolex 24 At Daytona", "2027-01-30T18:40:00Z")


def test_end_to_end(ctx, monkeypatch):
    result = run(ctx, monkeypatch)
    daytona, sebring, detroit = result.events
    assert [e.round for e in result.events] == [1, 2, 3]
    assert daytona.circuit.id == "daytona" and daytona.is_special and sebring.is_special and not detroit.is_special

    race = daytona.sessions[-1]
    assert race.id == "imsa-2027-r01-race" and race.name == "Race"
    assert race.startUtc == datetime(2027, 1, 30, 18, 40, tzinfo=timezone.utc)
    assert race.endUtc - race.startUtc == timedelta(hours=24)
    assert [s.name for s in daytona.sessions] == ["Practice 1", "Qualifying", "Practice 2", "Practice 3", "Race"]

    assert [s.name for s in sebring.sessions] == ["Race weekend"]       # "Coming Soon" ignored
    assert not sebring.sessions[0].timeConfirmed
    assert [s.name for s in detroit.sessions] == ["Race weekend"]


def test_past_season_has_no_page(ctx, monkeypatch):
    run(ctx, monkeypatch)
    assert pipeline.run("imsa", 2026, ctx) is None
