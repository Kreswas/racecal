"""Adapter context and result types."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import httpx

from racecal.circuits import CircuitRegistry
from racecal.models import Event


@dataclass
class Context:
    root: Path
    circuits: CircuitRegistry
    now: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    warnings: list[str] = field(default_factory=list)
    _client: httpx.Client | None = None

    @property
    def sources_dir(self) -> Path:
        return self.root / "sources"

    @property
    def client(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(timeout=20, follow_redirects=True,
                                        headers={"User-Agent": "racecal (personal project)"})
        return self._client

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)

    def close(self) -> None:
        if self._client is not None:
            self._client.close()


@dataclass
class Result:
    events: list[Event]
    source: str
