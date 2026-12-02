from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from racecal import pipeline
from racecal.adapters import nascar
from racecal.adapters.base import Context
from racecal.circuits import CircuitRegistry
from racecal.models import SessionType

ROOT = Path(__file__).resolve().parent.parent
NOW = datetime(2026, 12, 2, 20, 0, tzinfo=timezone.utc)


def item(name, run_type, start):
    return {"event_name": name, "notes": " ", "run_type": run_type, "start_time_utc": start}


RACES_2026 = [
    {"race_name": "Cook Out Clash", "race_type_id": 2, "track_name": "Bowman Gray Stadium",
     "race_date": "2026-02-01T00:00:00", "scheduled_distance": 50, "total_race_time": "", "schedule": []},
    {"race_name": "DAYTONA 500", "race_type_id": 1, "track_name": "Daytona International Speedway",
     "race_date": "2026-02-15T00:00:00", "scheduled_distance": 500, "total_race_time": "3:23:56", "schedule": [
         item("Hauler Showcase", 0, "2026-02-10T21:00:00"),
         item("Practice 1", 1, "2026-02-11T15:00:00"),
         item("Qualifying (Impound)", 2, "2026-02-12T01:15:00"),
         item("Garage Hours", 0, "2026-02-13T15:00:00"),
         item("Practice 2", 1, "2026-02-13T22:35:00"),
         item("Driver Introductions", 0, "2026-02-15T18:15:00"),
         item("Race", 3, "2026-02-15T18:30:00")]},
    {"race_name": "Toyota / Save Mart 350", "race_type_id": 1, "track_name": "Sonoma Raceway",
     "race_date": "2026-06-28T00:00:00", "scheduled_distance": 218.9, "total_race_time": "", "schedule": [
         item("Practice", 1, "2026-06-27T18:00:00"), item("Race", 3, "2026-06-28T19:30:00")]},
]
RACES_2027 = [
    {"race_name": "NSCAR Cup Series Race at Talladega", "race_type_id": 1, "track_name": "Talladega Superspeedway",
     "race_date": "2027-04-25T00:00:00", "scheduled_distance": 500.08, "total_race_time": "", "schedule": []},
    {"race_name": "Coca-Cola 600", "race_type_id": 1, "track_name": "Charlotte Motor Speedway",
     "race_date": "2027-05-30T00:00:00", "scheduled_distance": 600, "total_race_time": "", "schedule": []},
]


@pytest.fixture
def ctx():
    c = Context(root=ROOT, circuits=CircuitRegistry.load(ROOT / "sources" / "circuits.yaml"), now=NOW)

    def handler(req):
        if "/2026/1/" in req.url.path:
            return httpx.Response(200, json=RACES_2026)
        if "/2027/1/" in req.url.path:
            return httpx.Response(200, json=RACES_2027)
        return httpx.Response(403, text="<Error><Code>AccessDenied</Code></Error>")

    c._client = httpx.Client(transport=httpx.MockTransport(handler))
    yield c
    c.close()


def test_2026_points_races_only(ctx):
    d500, sonoma = pipeline.run("nascar-cup", 2026, ctx).events      # Clash (exhibition) left out
    assert (d500.round, d500.circuit.id, d500.is_special) == (1, "daytona", True)
    assert [s.name for s in d500.sessions] == ["Practice 1", "Qualifying (Impound)", "Practice 2", "Race"]
    race = d500.sessions[-1]
    assert race.id == "nascar-cup-2026-r01-race" and race.startUtc == datetime(2026, 2, 15, 18, 30, tzinfo=timezone.utc)
    assert race.endUtc - race.startUtc == timedelta(hours=3, minutes=23, seconds=56)   # actual race time
    assert sonoma.round == 2 and sonoma.circuit.id == "sonoma" and not sonoma.is_special


def test_estimated_length_for_future_races():
    assert nascar.race_length({"scheduled_distance": 600}) == timedelta(hours=4, minutes=30)
    assert nascar.race_length({"scheduled_distance": 218.9}) == timedelta(hours=2, minutes=30)   # minimum


def test_2027_without_schedule(ctx):
    tal, clt = pipeline.run("nascar-cup", 2027, ctx).events
    assert tal.name == "NASCAR Cup Series Race at Talladega"        # source typo fixed
    assert [s.name for s in clt.sessions] == ["Race"] and not clt.sessions[0].timeConfirmed
    assert clt.sessions[0].startUtc.date().isoformat() == "2027-05-30"


def test_unpublished_season(ctx):
    assert pipeline.run("nascar-cup", 2028, ctx) is None
