import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from racecal import ics, store
from racecal.circuits import CircuitRegistry
from racecal.adapters import f1
from racecal.models import Series, SessionType

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "jolpica_sample.json").read_text())
NOW = datetime(2026, 12, 2, 20, 0, tzinfo=timezone.utc)
F1 = Series(id="f1", name="Formula One", shortName="F1", category="open-wheel", color="#E10600")


def events():
    return f1.transform(FIXTURE, now=NOW)


def test_normal_weekend():
    e = events()[0]
    assert e.id == "f1-2027-r01"
    assert e.circuit.timezone == "Australia/Melbourne"
    assert [s.id for s in e.sessions] == [
        "f1-2027-r01-fp1", "f1-2027-r01-fp2", "f1-2027-r01-fp3", "f1-2027-r01-quali", "f1-2027-r01-race"]
    race = e.sessions[-1]
    assert race.startUtc == datetime(2027, 3, 14, 4, 0, tzinfo=timezone.utc)
    assert race.endUtc - race.startUtc == timedelta(hours=2)


def test_sprint_weekend_sorted_chronologically():
    e = events()[1]
    assert e.circuit.timezone == "Europe/Vienna"
    types = [s.type for s in e.sessions]
    assert types == [SessionType.practice, SessionType.sprint_qualifying, SessionType.sprint,
                     SessionType.qualifying, SessionType.race]


def test_missing_time_is_tbc():
    e = events()[2]
    assert all(not s.timeConfirmed for s in e.sessions)


def test_ics_output():
    out = ics.build_calendar("F1 2027", [(F1, e) for e in events()], now=NOW)
    assert out.startswith("BEGIN:VCALENDAR\r\n") and out.endswith("END:VCALENDAR\r\n")
    assert out.count("BEGIN:VEVENT") == 5 + 5 + 2
    assert "UID:f1-2027-r01-race@racecal" in out
    assert "DTSTART:20270314T040000Z" in out
    assert "DTSTART;VALUE=DATE:20271003" in out
    assert "STATUS:TENTATIVE" in out
    assert '\\, "Night Race"' in out
    assert all(len(l.encode()) <= 75 for l in out.split("\r\n"))


def test_updated_at_stays_stable_when_nothing_changes(tmp_path):
    (tmp_path / "series.json").write_text("[]")
    store.write_season(tmp_path, "f1", 2027, "test", events())
    later = f1.transform(FIXTURE, now=NOW + timedelta(days=1))
    _, changed = store.write_season(tmp_path, "f1", 2027, "test", later)
    assert changed == 0

    moved = json.loads(json.dumps(FIXTURE))
    moved["MRData"]["RaceTable"]["Races"][0]["time"] = "05:00:00Z"
    _, changed = store.write_season(tmp_path, "f1", 2027, "test", f1.transform(moved, now=NOW + timedelta(days=2)))
    assert changed == 1


def test_unchanged_run_leaves_file_untouched_and_removals_count(tmp_path):
    path, _ = store.write_season(tmp_path, "f1", 2027, "test", events())
    before = path.read_bytes()
    store.write_season(tmp_path, "f1", 2027, "test", f1.transform(FIXTURE, now=NOW + timedelta(days=1)))
    assert path.read_bytes() == before
    _, changed = store.write_season(tmp_path, "f1", 2027, "test", events()[:2])
    assert changed == 1


def test_circuits_come_from_registry():
    reg = CircuitRegistry.load(Path(__file__).parent.parent / "sources" / "circuits.yaml")
    warnings = []
    payload = json.loads(json.dumps(FIXTURE))
    payload["MRData"]["RaceTable"]["Races"][2]["Circuit"]["circuitId"] = "not_a_real_id"
    payload["MRData"]["RaceTable"]["Races"][2]["Circuit"]["circuitName"] = "Somewhere Raceway"
    ev = f1.transform(payload, now=NOW, circuits=reg, warn=warnings.append)
    assert ev[0].circuit.id == "albert_park" and ev[0].circuit.name == "Albert Park Circuit"
    assert ev[1].circuit.id == "red_bull_ring"
    assert ev[2].circuit.id is None and ev[2].circuit.timezone == "Asia/Singapore"
    assert len(warnings) == 1 and "not_a_real_id" in warnings[0]
