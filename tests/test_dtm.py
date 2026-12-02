from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from racecal import pipeline
from racecal.adapters import dtm
from racecal.adapters.base import Context
from racecal.circuits import CircuitRegistry
from racecal.models import SessionType

ROOT = Path(__file__).resolve().parent.parent
NOW = datetime(2026, 12, 2, 20, 0, tzinfo=timezone.utc)


def ev(slug, num, name, track, start, end, category, series=("DTM",), hide=False):
    return {"slug": slug, "eventNumber": num, "name": name, "racetrack": {"name": track}, "startTime": start,
            "endTime": end, "eventCategory": category, "raceSeries": list(series), "hideOnOverview": hide}


def row(start, end, label, series="DTM", headline="DTM"):
    return {"start": start, "end": end, "label": label, "raceSeries": series, "headline": headline}


LISTING = {"events": [
    ev("red-bull-ring-2026", 1, "Red Bull Ring by VKB-Bank", "Red Bull Ring",
       "2026-04-23T22:00:00+00:00", "2026-04-26T21:59:00+00:00", "DTM 2026"),
    ev("norisring-2026", 4, "Norisring", "Norisring", "2026-07-02T22:00:00+00:00", "2026-07-05T21:59:00+00:00", "DTM 2026"),
    ev("gt-masters-2026", 1, "GT Masters", "Red Bull Ring", "2026-04-23T22:00:00+00:00", "2026-04-26T21:59:00+00:00",
       "ADAC GT Masters 2026", series=("ADAC GT Masters",)),
    ev("red-bull-ring-2027", 1, "Red Bull Ring by VKB-Bank", "Red Bull Ring",
       "2027-04-22T22:01:00+00:00", "2027-04-25T21:59:00+00:00", "DTM 2027"),
]}
DETAILS = {
    "red-bull-ring-2026": [
        row("2026-04-24T06:10:00+00:00", "2026-04-24T06:55:00+00:00", "Free practice 1", None, "ADAC GT4 GERMANY"),
        row("2026-04-24T08:25:00+00:00", "2026-04-24T09:00:00+00:00", "Free practice 1"),
        row("2026-04-24T10:15:00+00:00", "2026-04-24T10:35:00+00:00", "Free practice 2"),
        row("2026-04-25T07:40:00+00:00", "2026-04-25T08:00:00+00:00", "Qualifying 1"),
        row("2026-04-25T11:30:00+00:00", "2026-04-25T12:30:00+00:00", "Race 1"),
        row("2026-04-26T07:30:00+00:00", "2026-04-26T07:50:00+00:00", "Qualiyfing 2"),   # real typo seen at Sachsenring
        row("2026-04-26T11:30:00+00:00", "2026-04-26T12:30:00+00:00", "Race 2")],
    "norisring-2026": [
        row("2026-07-04T07:35:00+00:00", "2026-07-04T07:55:00+00:00", "Qualifying 1 Group A"),
        row("2026-07-04T08:00:00+00:00", "2026-07-04T08:20:00+00:00", "Qualifying 1 Group B"),
        row("2026-07-04T11:30:00+00:00", "2026-07-04T12:30:00+00:00", "Race 1")],
    "red-bull-ring-2027": [],
}


@pytest.fixture
def ctx(monkeypatch):
    monkeypatch.setattr(dtm._time, "sleep", lambda s: None)
    c = Context(root=ROOT, circuits=CircuitRegistry.load(ROOT / "sources" / "circuits.yaml"), now=NOW)

    def handler(req):
        q = req.url.params["query"]
        if q == "events":
            return httpx.Response(200, json=LISTING)
        return httpx.Response(200, json={"events": [{"timetable": DETAILS[req.url.params["slug"]]}]})

    c._client = httpx.Client(transport=httpx.MockTransport(handler))
    yield c
    c.close()


def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


def test_listing_keeps_only_dtm_of_the_season():
    assert [e["slug"] for e in dtm.season_events(LISTING, 2026)] == ["red-bull-ring-2026", "norisring-2026"]


def test_2026(ctx):
    rbr, nori = pipeline.run("dtm", 2026, ctx).events
    assert (rbr.round, rbr.circuit.id, nori.round, nori.circuit.id) == (1, "red_bull_ring", 4, "norisring")
    assert [s.name for s in rbr.sessions] == ["Free practice 1", "Free practice 2", "Qualifying 1", "Race 1",
                                              "Qualifying 2", "Race 2"]      # GT4 row filtered out, typo fixed
    fp1 = rbr.sessions[0]
    assert fp1.startUtc == utc(2026, 4, 24, 8, 25) and fp1.endUtc == utc(2026, 4, 24, 9, 0)
    race2 = rbr.sessions[-1]
    assert race2.type == SessionType.race and race2.endUtc - race2.startUtc == timedelta(hours=1)
    assert [s.id for s in nori.sessions][:2] == ["dtm-2026-r04-qualifying-1-group-a", "dtm-2026-r04-qualifying-1-group-b"]


def test_2027_weekend_dates_are_local(ctx):
    (rbr,) = pipeline.run("dtm", 2027, ctx).events
    weekend = rbr.sessions[0]
    assert weekend.name == "Race weekend" and not weekend.timeConfirmed
    # 2027-04-22T22:01Z is already 23 April in Austria
    assert (weekend.startUtc.date().isoformat(), weekend.endUtc.date().isoformat()) == ("2027-04-23", "2027-04-25")
