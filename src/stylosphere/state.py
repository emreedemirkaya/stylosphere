from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from stylosphere.config import ROOT

STATE_FILE = ROOT / "data" / "state.json"
MAX_MESSAGES = 60


class State:
    def __init__(self, path: Path | None = STATE_FILE):
        self.path = path
        self.data: dict = {}
        if path and path.exists():
            try:
                self.data = json.loads(path.read_text(encoding="utf-8"))
            except ValueError:
                self.data = {}

    def save(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    def get(self, key: str, default=None):
        return self.data.get(key, default)

    def set(self, key: str, value) -> None:
        self.data[key] = value
        self.save()

    def set_many(self, values: dict) -> None:
        self.data.update(values)
        self.save()

    # --- gün içinde gösterilen kombinler (aynı kombini tekrar göstermemek için)
    def shown(self, style_key: str, today: date | None = None) -> list[list[str]]:
        day = (today or date.today()).isoformat()
        entry = self.data.get("shown") or {}
        if entry.get("date") != day:
            return []
        return entry.get("styles", {}).get(style_key, [])

    def add_shown(self, style_key: str, ids: list[str], today: date | None = None) -> None:
        day = (today or date.today()).isoformat()
        entry = self.data.get("shown") or {}
        if entry.get("date") != day:
            entry = {"date": day, "styles": {}}
        entry["styles"].setdefault(style_key, []).append(list(ids))
        self.data["shown"] = entry
        self.save()

    # --- mesaj numarası -> kombin ("Giydim" butonu hangi kombine ait?)
    def remember_message(self, message_id: int, style_key: str, ids: list[str]) -> None:
        msgs = self.data.setdefault("messages", {})
        msgs[str(message_id)] = {"style": style_key, "items": list(ids)}
        while len(msgs) > MAX_MESSAGES:
            msgs.pop(next(iter(msgs)))
        self.save()

    def message(self, message_id: int) -> dict | None:
        return self.data.get("messages", {}).get(str(message_id))