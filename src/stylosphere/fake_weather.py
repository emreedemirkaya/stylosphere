from stylosphere.weather import WeatherSummary, build_summary


def make_weather(feels: float, rain: bool = False, wind: float = 10, gust: float | None = None,
                 uv: float = 3, code: int | None = None, swing: float = 0.0,
                 city: str = "Test") -> WeatherSummary:
    gust = gust if gust is not None else wind + 8
    code = code if code is not None else (63 if rain else 3)
    feels_list = [feels - swing / 2] * 12 + [feels + swing / 2] * 12
    raw = {
        "current": {"temperature_2m": feels + 2, "apparent_temperature": feels_list[8]},
        "hourly": {
            "time": [f"2026-11-28T{h:02d}:00" for h in range(24)],
            "temperature_2m": [f + 2 for f in feels_list],
            "apparent_temperature": feels_list,
            "precipitation_probability": [80 if rain else 0] * 24,
            "precipitation": [1.5 if rain else 0.0] * 24,
            "wind_speed_10m": [wind] * 24,
            "wind_gusts_10m": [gust] * 24,
        },
        "daily": {"weather_code": [code], "uv_index_max": [uv]},
    }
    return build_summary(raw, city)


SCENARIOS = {
    "sıcak (31°C)": dict(feels=31, uv=8, code=0),
    "ılık (21°C)": dict(feels=21, code=1),
    "serin (14°C)": dict(feels=14, code=3),
    "yağmurlu (12°C)": dict(feels=12, rain=True),
    "soğuk (4°C)": dict(feels=4, code=3),
    "rüzgarlı (15°C)": dict(feels=15, wind=45),
    "bugün (11°C, rüzgarlı)": dict(feels=10.7, wind=30, code=3),
}


def scenario(name: str) -> WeatherSummary:
    return make_weather(city=name, **SCENARIOS[name])