import asyncio

import httpx

from stylosphere.weather import build_summary, search_places


def make_raw(feels, temps=None, prob=0, rain=0.0, wind=10, gust=15, uv=3, code=0):
    """24 saatlik sahte Open-Meteo verisi. feels: 24 elemanlı liste ya da tek sayı."""
    feels = feels if isinstance(feels, list) else [feels] * 24
    temps = temps or feels
    return {
        "current": {"temperature_2m": temps[8], "apparent_temperature": feels[8]},
        "hourly": {
            "time": [f"2026-11-28T{h:02d}:00" for h in range(24)],
            "temperature_2m": temps,
            "apparent_temperature": feels,
            "precipitation_probability": [prob] * 24,
            "precipitation": [rain] * 24,
            "wind_speed_10m": [wind] * 24,
            "wind_gusts_10m": [gust] * 24,
        },
        "daily": {"weather_code": [code], "uv_index_max": [uv]},
    }


def test_hot_day():
    w = build_summary(make_raw(30, uv=8), "Test")
    assert w.feels_avg == 30 and w.high_uv
    assert not w.rain_expected and not w.windy and not w.needs_removable_layer


def test_cool_day():
    w = build_summary(make_raw(14, code=3), "Test")
    assert w.condition == "Kapalı" and 13 < w.feels_avg < 15


def test_rainy_day():
    w = build_summary(make_raw(12, prob=80, rain=1.2, code=63), "Test")
    assert w.rain_expected and w.condition == "Yağmurlu"
    assert w.precip_total_mm > 0.5


def test_cold_day():
    w = build_summary(make_raw(2, code=71), "Test")
    assert w.feels_max < 3 and w.condition == "Hafif karlı"


def test_windy_day():
    assert build_summary(make_raw(15, wind=40, gust=60), "Test").windy


def test_big_swing_needs_layer():
    feels = [8] * 8 + [10, 12, 15, 18, 20, 21, 20, 18, 15, 12, 10, 9, 9, 9, 9, 9]
    w = build_summary(make_raw(feels), "Test")
    assert w.swing >= 8 and w.needs_removable_layer


def test_night_hours_ignored():
    feels = [-10] * 6 + [15] * 18          # gece çok soğuk, gündüz 15
    w = build_summary(make_raw(feels), "Test")
    assert w.feels_min == 15


def test_search_places_prefers_region():
    def handler(request):
        return httpx.Response(200, json={"results": [
            {"name": "Ereğli", "admin1": "Konya", "latitude": 37.5, "longitude": 34.0},
            {"name": "Marmaraereğlisi", "admin1": "Tekirdağ", "latitude": 40.97, "longitude": 27.95},
        ]})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await search_places("Marmaraereğlisi", region="Tekirdağ", client=c)

    places = asyncio.run(run())
    assert places[0].admin1 == "Tekirdağ"

def test_rain_hours_window_and_text():
    raw = make_raw(12)
    probs = [0] * 24
    for h in (14, 15, 16, 20):
        probs[h] = 60
    raw["hourly"]["precipitation_probability"] = probs
    w = build_summary(raw, "Test")
    assert w.rain_expected
    assert w.rain_window_text == "14:00–17:00, 20:00–21:00"
    assert "14:00–17:00" in w.text()


def test_light_rain_chance_counts_but_low_does_not():
    assert build_summary(make_raw(12, prob=30), "Test").rain_expected
    assert not build_summary(make_raw(12, prob=20), "Test").rain_expected