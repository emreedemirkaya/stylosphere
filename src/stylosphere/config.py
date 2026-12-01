from pathlib import Path

import yaml
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[2]


class BundleItem(BaseModel):
    style: str
    count: int = 1


class Settings(BaseModel):
    city: str
    region: str = ""
    country_code: str = "TR"
    timezone: str = "Europe/Istanbul"
    notify_time: str = "08:00"
    default_style: str = "gunluk"
    daily_bundle: list[BundleItem] = []
    history_days: int = 7
    public_transport: bool = False
    morning_late_until: str = "22:00"
    morning_enabled: bool = True
    # İsteğe bağlı: şehir aramada sorun olursa koordinatı elle verebilirsin
    latitude: float | None = None
    longitude: float | None = None


def load_settings(path: Path | None = None) -> Settings:
    path = path or ROOT / "config" / "settings.yaml"
    with open(path, encoding="utf-8") as f:
        return Settings(**yaml.safe_load(f))