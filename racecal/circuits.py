"""Circuit lookup (sources/circuits.yaml)."""

from __future__ import annotations

from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from racecal.models import Circuit


class UnknownCircuit(KeyError):
    pass


class CircuitRegistry:
    def __init__(self, entries: list[dict]):
        self._by_key: dict[str, Circuit] = {}
        for e in entries:
            ZoneInfo(e["timezone"])  # validates the name
            c = Circuit(id=e["id"], name=e["name"], city=e.get("city"),
                        country=e["country"], timezone=e["timezone"])
            for key in dict.fromkeys(k.casefold() for k in [e["id"], *e.get("aliases", [])]):
                if key in self._by_key:
                    raise ValueError(f"circuits.yaml: key '{key}' used twice")
                self._by_key[key] = c

    @classmethod
    def load(cls, path: Path) -> "CircuitRegistry":
        return cls(yaml.safe_load(path.read_text(encoding="utf-8")) or [])

    def get(self, key: str) -> Circuit:
        try:
            return self._by_key[key.casefold()]
        except KeyError:
            raise UnknownCircuit(f"circuit '{key}' is not in sources/circuits.yaml") from None

    def find(self, key: str) -> Circuit | None:
        return self._by_key.get(key.casefold())

    def find_by_name(self, name: str) -> Circuit | None:
        wanted = name.casefold().strip()
        return next((c for c in self._by_key.values() if c.name.casefold() == wanted), None)
