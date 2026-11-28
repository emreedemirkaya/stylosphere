from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from stylosphere.config import ROOT

HISTORY_FILE = ROOT / "data" / "history.json"


class History:
    def __init__(self, path: Path | None = HISTORY_FILE):
        self.path = path
        self.entries: list[dict] = []
        if path and path.exists():
            try:
                self.entries = json.loads(path.read_text(encoding="utf-8"))
            except ValueError:
                self.entries = []

    def add(self, style: str, item_ids: list[str], day: date | None = None) -> None:
        self.entries.append({"date": (day or date.today()).isoformat(),
                             "style": style, "items": sorted(item_ids)})
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.entries, ensure_ascii=False, indent=1), encoding="utf-8")

    def recent(self, days: int = 7, today: date | None = None) -> list[dict]:
        today = today or date.today()
        return [e for e in self.entries if 0 <= (today - date.fromisoformat(e["date"])).days <= days]

    def recent_sets(self, days: int = 7, today: date | None = None) -> set[frozenset]:
        return {frozenset(e["items"]) for e in self.recent(days, today)}

    def recent_counts(self, days: int = 7, today: date | None = None) -> dict[str, int]:
        counts: dict[str, int] = {}
        for e in self.recent(days, today):
            for i in e["items"]:
                counts[i] = counts.get(i, 0) + 1
        return counts