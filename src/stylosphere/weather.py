"""Open-Meteo ile hava durumu (key gerekmez).

Akış: şehir adı -> koordinat (geocoding) -> günlük/saatlik tahmin -> WeatherSummary.
build_summary() saf bir fonksiyondur (ağ kullanmaz), bu yüzden kolay test edilir.
"""
from __future__ import annotations

import asyncio
import unicodedata
from statistics import mean

import httpx
from pydantic import BaseModel

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

# Eşikler (stil motoru da bunları kullanır)
RAIN_PROB_THRESHOLD = 30      # % gün içi en yüksek yağış ihtimali
RAIN_MM_THRESHOLD = 0.2       # mm toplam yağış
RAIN_HOUR_PROB = 30           # % bir saatin "yağışlı" sayılma eşiği
RAIN_HOUR_MM = 0.1            # mm bir saatin "yağışlı" sayılma eşiği
WIND_THRESHOLD_KMH = 30       # rüzgarlı sayılma sınırı
UV_HIGH = 6                   # yüksek UV
SWING_THRESHOLD = 8           # gün içi fark (°C): çıkarılabilir katman


class WeatherError(Exception):
    """Hava durumu alınamadığında fırlatılır."""


class Place(BaseModel):
    name: str
    admin1: str = ""
    latitude: float
    longitude: float
    timezone: str = "Europe/Istanbul"


class HourPoint(BaseModel):
    hour: int
    temp: float
    feels: float
    precip_prob: float
    wind: float
    precip: float = 0.0       # mm


class WeatherSummary(BaseModel):
    city: str
    condition: str            # Türkçe kısa durum ("Yağmurlu" vb.)
    temp_now: float
    feels_now: float
    temp_min: float
    temp_max: float
    feels_min: float
    feels_max: float
    feels_avg: float          # stil motoru sıcaklık bandı için bunu kullanır
    swing: float              # gün içi hissedilen fark (max - min)
    precip_prob_max: float
    precip_total_mm: float
    wind_max: float           # km/h
    gust_max: float
    uv_max: float
    hourly: list[HourPoint]

    @property
    def rain_hours(self) -> list[int]:
        """Yağış beklenen saatler (08:00-22:00 penceresi içinde)."""
        return [p.hour for p in self.hourly
                if p.precip_prob >= RAIN_HOUR_PROB or p.precip >= RAIN_HOUR_MM]

    @property
    def rain_window_text(self) -> str:
        """Örn. '14:00–17:00, 20:00–21:00'. Yağış yoksa boş metin."""
        hours = self.rain_hours
        if not hours:
            return ""
        ranges, start, prev = [], hours[0], hours[0]
        for h in hours[1:]:
            if h == prev + 1:
                prev = h
                continue
            ranges.append((start, prev))
            start = prev = h
        ranges.append((start, prev))
        return ", ".join(f"{a:02d}:00–{b + 1:02d}:00" for a, b in ranges)

    @property
    def rain_expected(self) -> bool:
        return (bool(self.rain_hours) or self.precip_prob_max >= RAIN_PROB_THRESHOLD
                or self.precip_total_mm >= RAIN_MM_THRESHOLD)

    @property
    def windy(self) -> bool:
        return self.wind_max >= WIND_THRESHOLD_KMH or self.gust_max >= WIND_THRESHOLD_KMH + 10

    @property
    def high_uv(self) -> bool:
        return self.uv_max >= UV_HIGH

    @property
    def needs_removable_layer(self) -> bool:
        return self.swing >= SWING_THRESHOLD

    def text(self) -> str:
        parts = [
            f"{self.city}: {self.condition}, {self.temp_now:.0f}°C (hissedilen {self.feels_now:.0f}°C)",
            f"gün içi hissedilen {self.feels_min:.0f}–{self.feels_max:.0f}°C",
        ]
        if self.rain_expected:
            when = self.rain_window_text
            where = f"{when} arası " if when else ""
            parts.append(f"yağış {where}bekleniyor (ihtimal %{self.precip_prob_max:.0f}, "
                         f"{self.precip_total_mm:.1f} mm)")
        if self.windy:
            parts.append(f"rüzgar {self.wind_max:.0f} km/s")
        if self.high_uv:
            parts.append(f"UV yüksek ({self.uv_max:.0f})")
        return ", ".join(parts)


# WMO hava kodları -> Türkçe
WEATHER_CODES = {
    0: "Açık", 1: "Çoğunlukla açık", 2: "Parçalı bulutlu", 3: "Kapalı",
    45: "Sisli", 48: "Sisli",
    51: "Çise", 53: "Çise", 55: "Yoğun çise", 56: "Dondurucu çise", 57: "Dondurucu çise",
    61: "Hafif yağmurlu", 63: "Yağmurlu", 65: "Kuvvetli yağmurlu",
    66: "Dondurucu yağmur", 67: "Dondurucu yağmur",
    71: "Hafif karlı", 73: "Karlı", 75: "Yoğun karlı", 77: "Kar taneleri",
    80: "Hafif sağanak", 81: "Sağanak", 82: "Şiddetli sağanak",
    85: "Kar sağanağı", 86: "Kar sağanağı",
    95: "Fırtınalı", 96: "Dolulu fırtına", 99: "Dolulu fırtına",
}


def _fold(text: str) -> str:
    """Türkçe karakterleri sadeleştirir (ğ->g, ı->i ...)."""
    text = text.replace("ı", "i").replace("İ", "I")
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


async def _get_json(client: httpx.AsyncClient, url: str, params: dict, retries: int = 3) -> dict:
    """GET isteği; geçici hatalarda artan bekleme ile tekrar dener."""
    for attempt in range(retries):
        try:
            r = await client.get(url, params=params, timeout=15)
            r.raise_for_status()
            return r.json()
        except httpx.HTTPError as e:
            if attempt == retries - 1:
                raise WeatherError(f"Open-Meteo isteği başarısız: {e}") from e
            await asyncio.sleep(2 ** attempt)
    raise WeatherError("Beklenmeyen hata")


async def search_places(name: str, region: str = "", country_code: str = "TR",
                        client: httpx.AsyncClient | None = None) -> list[Place]:
    """Şehir arar. Bulunamazsa sadeleştirilmiş yazımla tekrar dener.
    `region` verilirse (örn. Tekirdağ) o ile ait sonuçlar öne alınır."""
    own = client is None
    client = client or httpx.AsyncClient()
    try:
        for candidate in dict.fromkeys([name, _fold(name)]):
            params = {"name": candidate, "count": 10, "language": "tr", "format": "json"}
            if country_code:
                params["countryCode"] = country_code
            data = await _get_json(client, GEOCODE_URL, params)
            results = data.get("results") or []
            if not results:
                continue
            places = [
                Place(name=r["name"], admin1=r.get("admin1", ""), latitude=r["latitude"],
                      longitude=r["longitude"], timezone=r.get("timezone", "Europe/Istanbul"))
                for r in results
            ]
            if region:
                key = _fold(region).lower()
                places.sort(key=lambda p: key not in _fold(p.admin1).lower())
            return places
        return []
    finally:
        if own:
            await client.aclose()


async def fetch_forecast(place: Place, timezone: str = "Europe/Istanbul",
                         client: httpx.AsyncClient | None = None) -> dict:
    params = {
        "latitude": place.latitude,
        "longitude": place.longitude,
        "timezone": timezone,
        "forecast_days": 1,
        "wind_speed_unit": "kmh",
        "current": "temperature_2m,apparent_temperature",
        "hourly": "temperature_2m,apparent_temperature,precipitation_probability,"
                  "precipitation,wind_speed_10m,wind_gusts_10m",
        "daily": "weather_code,uv_index_max",
    }
    own = client is None
    client = client or httpx.AsyncClient()
    try:
        return await _get_json(client, FORECAST_URL, params)
    finally:
        if own:
            await client.aclose()


def build_summary(raw: dict, city: str, window: tuple[int, int] = (8, 22)) -> WeatherSummary:
    """Ham Open-Meteo verisinden özet çıkarır. window: gün içi değerlendirilen saat aralığı."""
    h = raw["hourly"]
    idx = [i for i, t in enumerate(h["time"]) if window[0] <= int(t[11:13]) <= window[1]]
    if not idx:
        raise WeatherError("Saatlik veri bulunamadı")

    def vals(key: str) -> list[float]:
        return [h[key][i] for i in idx if h[key][i] is not None]

    temps, feels = vals("temperature_2m"), vals("apparent_temperature")
    if not temps or not feels:
        raise WeatherError("Sıcaklık verisi eksik")
    probs = vals("precipitation_probability") or [0]
    rain = vals("precipitation") or [0]
    wind = vals("wind_speed_10m") or [0]
    gust = vals("wind_gusts_10m") or [0]

    cur = raw.get("current") or {}
    temp_now = cur.get("temperature_2m", temps[0])
    feels_now = cur.get("apparent_temperature", feels[0])

    daily = raw.get("daily") or {}
    code = (daily.get("weather_code") or [None])[0]
    uv = (daily.get("uv_index_max") or [0])[0] or 0

    hourly = [
        HourPoint(hour=int(h["time"][i][11:13]), temp=h["temperature_2m"][i],
                  feels=h["apparent_temperature"][i],
                  precip_prob=h["precipitation_probability"][i] or 0,
                  wind=h["wind_speed_10m"][i] or 0,
                  precip=h["precipitation"][i] or 0)
        for i in idx
        if h["temperature_2m"][i] is not None and h["apparent_temperature"][i] is not None
    ]

    return WeatherSummary(
        city=city,
        condition=WEATHER_CODES.get(code, "Belirsiz"),
        temp_now=temp_now, feels_now=feels_now,
        temp_min=min(temps), temp_max=max(temps),
        feels_min=min(feels), feels_max=max(feels), feels_avg=mean(feels),
        swing=max(feels) - min(feels),
        precip_prob_max=max(probs), precip_total_mm=sum(rain),
        wind_max=max(wind), gust_max=max(gust),
        uv_max=uv, hourly=hourly,
    )


async def get_weather(city: str, region: str = "", country_code: str = "TR",
                      timezone: str = "Europe/Istanbul",
                      latitude: float | None = None, longitude: float | None = None) -> WeatherSummary:
    """Şehir adından (veya verilmişse koordinattan) bugünün özetini döndürür."""
    async with httpx.AsyncClient() as client:
        if latitude is not None and longitude is not None:
            place = Place(name=city, latitude=latitude, longitude=longitude, timezone=timezone)
        else:
            places = await search_places(city, region, country_code, client)
            if not places:
                raise WeatherError(f"Şehir bulunamadı: {city}")
            place = places[0]
        raw = await fetch_forecast(place, timezone, client)
    return build_summary(raw, place.name)


if __name__ == "__main__":
    # Hızlı deneme:  PYTHONPATH=src python -m stylosphere.weather [şehir]
    import sys
    from stylosphere.config import load_settings

    s = load_settings()
    name = sys.argv[1] if len(sys.argv) > 1 else s.city
    region = "" if len(sys.argv) > 1 else s.region
    w = asyncio.run(get_weather(name, region, s.country_code, s.timezone,
                                s.latitude if len(sys.argv) == 1 else None,
                                s.longitude if len(sys.argv) == 1 else None))
    print(w.text())
    print("Yağmur bekleniyor:", w.rain_expected, "| Rüzgarlı:", w.windy,
          "| Yüksek UV:", w.high_uv, "| Çıkarılabilir katman:", w.needs_removable_layer)
    for p in w.hourly[::2]:
        print(f"  {p.hour:02d}:00  {p.temp:5.1f}°C  hissedilen {p.feels:5.1f}°C  "
              f"yağış %{p.precip_prob:.0f}  rüzgar {p.wind:.0f} km/s")