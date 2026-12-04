import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from racecal import ics, pipeline
from racecal.adapters import f1calendar, manual
from racecal.adapters.base import Context
from racecal.circuits import CircuitRegistry, UnknownCircuit
from racecal.models import Series, SessionType, Status

ROOT = Path(__file__).resolve().parent.parent
FIX = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 12, 2, 20, 0, tzinfo=timezone.utc)
F2 = Series(id="f2", name="Formula 2", shortName="F2", category="open-wheel", color="#0090D0")


def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


@pytest.fixture
def ctx(tmp_path):
    (tmp_path / "sources").mkdir()
    shutil.copy(ROOT / "sources" / "circuits.yaml", tmp_path / "sources" / "circuits.yaml")
    c = Context(root=tmp_path, circuits=CircuitRegistry.load(tmp_path / "sources" / "circuits.yaml"), now=NOW)
    yield c
    c.close()


def write(ctx, rel, text):
    p = ctx.root / "sources" / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def test_real_registry_loads_and_resolves_aliases(ctx):
    assert ctx.circuits.get("austrian").id == "red_bull_ring"
    assert ctx.circuits.get("spanish").id == "catalunya"
    assert ctx.circuits.get("spanish-grand-prix").id == "madring"


def test_registry_rejects_bad_timezone_and_duplicate_keys():
    with pytest.raises(Exception):
        CircuitRegistry([{"id": "x", "name": "X", "country": "X", "timezone": "Europe/Wien"}])
    with pytest.raises(ValueError):
        CircuitRegistry([
            {"id": "a", "name": "A", "country": "X", "timezone": "UTC", "aliases": ["same"]},
            {"id": "b", "name": "B", "country": "X", "timezone": "UTC", "aliases": ["same"]},
        ])


def f2_events(ctx):
    return f1calendar.transform("f2", json.loads((FIX / "f1calendar_f2_2026.json").read_text()), 2026, ctx)


def test_f2_real_data_shape(ctx):
    events = f2_events(ctx)
    assert len(events) == 14
    assert all(len(e.sessions) == 4 for e in events)
    assert ctx.warnings == []


def test_f2_zero_coordinates_resolved_via_registry(ctx):
    miami = f2_events(ctx)[1]
    assert miami.circuit.id == "miami"
    assert miami.circuit.timezone == "America/New_York"


def test_f2_spielberg_times(ctx):
    e = f2_events(ctx)[5]
    assert e.name == "Spielberg" and e.circuit.id == "red_bull_ring"
    feature = e.sessions[-1]
    assert feature.id == "f2-2026-r06-feature" and feature.type == SessionType.race
    assert feature.startUtc == utc(2026, 6, 28, 8, 10)


def test_f2_unknown_slug(ctx):
    base = {"name": "X", "round": 1, "sessions": {"feature": "2027-01-01T10:00:00Z"}}
    with pytest.raises(UnknownCircuit):
        f1calendar.transform("f2", {"races": [{**base, "slug": "nowhere", "latitude": 0, "longitude": 0}]}, 2027, ctx)
    events = f1calendar.transform("f2", {"races": [{**base, "slug": "nowhere", "location": "Graz",
                                                    "latitude": 47.07, "longitude": 15.44}]}, 2027, ctx)
    assert events[0].circuit.timezone == "Europe/Vienna"
    assert any("nowhere" in w for w in ctx.warnings)


MANUAL = """
series: dtm
season: 2027
events:
  - round: 1
    name: Spielberg
    circuit: red_bull_ring
    tags: [special]
    sessions:
      - {type: race, name: Race 1, start: "2027-03-27 14:00", duration: 1h}
      - {type: race, name: Race 2, start: "2027-03-28 14:00", duration: 1h}
      - {type: practice, name: Practice, date: 2027-03-26}
  - round: 2
    name: Le Mans
    circuit: le_mans
    sessions:
      - {type: race, name: Race, start: "2027-06-12 16:00", end: "2027-06-13 16:00"}
  - round: 3
    name: Monza
    circuit: monza
    dates: [2027-09-03, 2027-09-05]
"""


def test_manual_local_times_respect_dst(ctx):
    write(ctx, "dtm/2027.yaml", MANUAL)
    e = manual.load("dtm", 2027, ctx).events[0]
    by_id = {s.id: s for s in e.sessions}
    assert by_id["dtm-2027-r01-race-1"].startUtc == utc(2027, 3, 27, 13, 0)  # CET
    assert by_id["dtm-2027-r01-race-2"].startUtc == utc(2027, 3, 28, 12, 0)  # CEST
    assert not by_id["dtm-2027-r01-practice"].timeConfirmed
    assert e.is_special


def test_manual_24h_and_dates_only(ctx):
    write(ctx, "dtm/2027.yaml", MANUAL)
    events = manual.load("dtm", 2027, ctx).events
    race = events[1].sessions[0]
    assert race.endUtc - race.startUtc == (utc(2027, 6, 13, 14) - utc(2027, 6, 12, 14))
    weekend = events[2].sessions[0]
    assert weekend.id == "dtm-2027-r03-weekend" and not weekend.timeConfirmed
    out = ics.build_calendar("t", [(F2, events[2])], now=NOW)
    assert "DTSTART;VALUE=DATE:20270903" in out and "DTEND;VALUE=DATE:20270906" in out


def test_manual_errors_are_specific(ctx):
    write(ctx, "dtm/2027.yaml", "events:\n  - {round: 1, name: X, circuit: red_bull_ring, "
                                "sessions: [{name: Race, start: '2027-05-01 14:00'}]}\n")
    with pytest.raises(manual.SourceError, match="duration"):
        manual.load("dtm", 2027, ctx)
    write(ctx, "dtm/2027.yaml", "events:\n  - {round: 1, name: X, circuit: no_such_circuit, dates: [2027-05-01, 2027-05-02]}\n")
    with pytest.raises(UnknownCircuit):
        manual.load("dtm", 2027, ctx)


SHIPPED = sorted(p for p in (ROOT / "sources").glob("*/*.yaml") if p.parent.name != "overrides")


@pytest.mark.parametrize("path", SHIPPED, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_every_shipped_source_file_is_valid(path):
    c = Context(root=ROOT, circuits=CircuitRegistry.load(ROOT / "sources" / "circuits.yaml"), now=NOW)
    result = manual.load(path.parent.name, int(path.stem), c)
    rounds = [e.round for e in result.events]
    assert rounds == sorted(set(rounds)), "rounds must be unique and in order"
    for e in result.events:
        for s in e.sessions:
            assert s.startUtc.year in (e.season - 1, e.season, e.season + 1), f"{s.id}: wrong year?"


def test_shipped_calendars_2027():
    c = Context(root=ROOT, circuits=CircuitRegistry.load(ROOT / "sources" / "circuits.yaml"), now=NOW)
    f1 = manual.load("f1", 2027, c).events
    assert len(f1) == 24 and sum("sprint" in e.tags for e in f1) == 10
    assert f1[21].circuit.timezone == "America/Los_Angeles"
    f2 = manual.load("f2", 2027, c).events
    assert len(f2) == 14 and f2[6].circuit.id == "red_bull_ring"


def fake_http(status=404, body=None):
    return httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(status, json=body)))


def test_falls_back_to_manual_when_dataset_has_no_season(ctx):
    ctx._client = fake_http(404)
    write(ctx, "f2/2027.yaml", "events:\n  - {round: 1, name: Sakhir, circuit: bahrain, dates: [2027-03-12, 2027-03-14]}\n")
    result = pipeline.run("f2", 2027, ctx)
    assert result.source.startswith("manual")


def test_prefers_dataset_when_available(ctx):
    ctx._client = fake_http(200, json.loads((FIX / "f1calendar_f2_2026.json").read_text()))
    write(ctx, "f2/2026.yaml", "events:\n  - {round: 1, name: X, circuit: bahrain, dates: [2026-03-12, 2026-03-14]}\n")
    assert pipeline.run("f2", 2026, ctx).source.startswith("f1calendar")


def test_overrides(ctx):
    ctx._client = fake_http(200, json.loads((FIX / "f1calendar_f2_2026.json").read_text()))
    write(ctx, "overrides/2026.yaml", """
events:
  f2-2026-r06: {tags: [special]}
sessions:
  f2-2026-r06-sprint: {start: "2026-06-27 15:00"}
  f2-2026-r09-feature: {status: cancelled}
  f2-2026-r99-feature: {status: cancelled}
""")
    events = pipeline.run("f2", 2026, ctx).events
    spielberg = events[5]
    sprint = next(s for s in spielberg.sessions if s.id.endswith("sprint"))
    assert sprint.startUtc == utc(2026, 6, 27, 13, 0)
    assert sprint.endUtc - sprint.startUtc == f1calendar.SESSION_MAPS["f2"]["sprint"][3]
    assert spielberg.is_special
    assert events[8].sessions[-1].status == Status.cancelled
    assert any("f2-2026-r99-feature" in w for w in ctx.warnings)


def test_index_lists_each_feed_once(tmp_path, monkeypatch):
    from racecal import cli
    data = tmp_path / "data"; (data / "2027").mkdir(parents=True)
    shutil.copy(ROOT / "data" / "series.json", data / "series.json")
    c = Context(root=ROOT, circuits=CircuitRegistry.load(ROOT / "sources" / "circuits.yaml"), now=NOW)
    for sid in ("indycar", "f2"):
        r = manual.load(sid, 2027, c)
        from racecal import store
        store.write_season(data, sid, 2027, r.source, r.events)
    monkeypatch.setattr(cli, "DATA_DIR", data)
    monkeypatch.setattr(cli, "OUT_DIR", tmp_path / "public")
    (tmp_path / "public" / "ics").mkdir(parents=True)
    (tmp_path / "public" / "ics" / "old.ics").write_text("stale")
    cli.cmd_ics(type("A", (), {"season": [2027]})())
    html = (tmp_path / "public" / "index.html").read_text(encoding="utf-8")
    feeds = re.findall(r'data-feed="([^"]+)"', html)
    assert feeds == ["ics/f2.ics", "ics/indycar.ics", "ics/specials.ics"]
    index = json.loads((tmp_path / "public" / "data" / "index.json").read_text(encoding="utf-8"))
    assert index["seasons"] == [2027] and index["files"]["2027"] == ["f2", "indycar"]
