from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from datetime import datetime, time as dtime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import httpx  # noqa: E402

from stylosphere.botlib import parse_time  # noqa: E402
from stylosphere.config import load_settings  # noqa: E402
from stylosphere.engine import generate_daily_bundle  # noqa: E402
from stylosphere.history import History  # noqa: E402
from stylosphere.morning import format_morning_message  # noqa: E402
from stylosphere.styles import load_styles  # noqa: E402
from stylosphere.wardrobe import Item  # noqa: E402
from stylosphere.weather import WeatherError, get_weather  # noqa: E402

MAX_WAIT_MIN = 40


def send_telegram(token: str, chat_id: str, text: str) -> bool:
    """Telegram'a düz metin gönderir. Hata mesajlarına istek adresi (token) yazılmaz."""
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    for attempt in range(3):
        try:
            r = httpx.post(url, json={"chat_id": chat_id, "text": text}, timeout=20)
            if r.status_code == 200:
                return True
            try:
                desc = r.json().get("description", "")
            except ValueError:
                desc = ""
            print(f"Telegram hatası: HTTP {r.status_code} {desc}")
            if r.status_code in (400, 401, 403):
                return False
        except httpx.HTTPError as e:
            print(f"Telegram isteği başarısız ({type(e).__name__})")
        time.sleep(3 * (attempt + 1))
    return False


def make_client():
    if os.environ.get("USE_GEMINI", "1") == "0":
        print("Gemini kapalı (USE_GEMINI=0): kural motoru kullanılacak.")
        return None
    if not (os.environ.get("GEMINI_API_KEY") and os.environ.get("GEMINI_TEXT_MODEL")):
        print("UYARI: GEMINI_API_KEY veya GEMINI_TEXT_MODEL boş: yalnızca kural motoru kullanılacak.")
        return None
    from stylosphere.gemini_client import GeminiClient
    try:
        return GeminiClient()
    except Exception as e:
        print(f"UYARI: Gemini istemcisi kurulamadı ({type(e).__name__}), kural motoru kullanılacak.")
        return None


def main() -> int:
    dry = os.environ.get("DRY_RUN") == "1"
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    owner = os.environ.get("TELEGRAM_OWNER_ID", "").strip()
    raw_wardrobe = os.environ.get("WARDROBE_JSON", "").strip()
    if not raw_wardrobe:
        print("HATA: WARDROBE_JSON boş.")
        return 1
    if not dry and not (token and owner.isdigit()):
        print("HATA: TELEGRAM_BOT_TOKEN veya TELEGRAM_OWNER_ID eksik/geçersiz.")
        return 1
    try:
        items = [Item(**d) for d in json.loads(raw_wardrobe)]
    except (ValueError, TypeError) as e:
        print(f"HATA: WARDROBE_JSON okunamadı ({type(e).__name__}).")
        return 1

    settings, styles = load_settings(), load_styles()
    tz = ZoneInfo(settings.timezone)
    today = datetime.now(tz).date()

    try:
        w = asyncio.run(get_weather(settings.city, settings.region, settings.country_code,
                                    settings.timezone, settings.latitude, settings.longitude))
    except WeatherError as e:
        print(f"Hava durumu alınamadı: {e}")
        if not dry:
            send_telegram(token, owner, "Günaydın! Hava durumunu alamadım, bugünkü kombin önerisi gelmedi. "
                                        "İstersen /kombin ile bilgisayardan isteyebilirsin.")
        return 1

    outs = generate_daily_bundle(items, styles, settings.daily_bundle, w, client=make_client(),
                                 history=History(path=None), today=today, use_cache=False,
                                 transit=settings.public_transport, variety_seed=today.isoformat())
    outs = [o for o in outs if o.item_ids]
    if not outs:
        print("Hiç kombin üretilemedi.")
        if not dry:
            send_telegram(token, owner, "Günaydın! Bugün kombin üretemedim, gardırop verisini kontrol et.")
        return 1
    print("Kombin kaynakları:", [o.source for o in outs])

    # Hedef saate kadar bekle (cron geç/erken tetiklenebilir)
    late_min = 0
    target_raw = parse_time(os.environ.get("TARGET_TIME", "")) if os.environ.get("TARGET_TIME") else None
    if target_raw and not dry:
        h, m = map(int, target_raw.split(":"))
        now = datetime.now(tz)
        target = datetime.combine(now.date(), dtime(h, m), tzinfo=tz)
        if now < target:
            wait = (target - now).total_seconds()
            if wait <= MAX_WAIT_MIN * 60:
                print(f"{wait / 60:.1f} dk bekleniyor (hedef {target_raw})...")
                time.sleep(wait)
            else:
                print("Hedef saat çok uzak, hemen gönderiliyor.")
        else:
            late_min = int((now - target).total_seconds() // 60)
            cutoff_h, cutoff_m = map(int, settings.morning_late_until.split(":"))
            if now.time() > dtime(cutoff_h, cutoff_m):
                print(f"{late_min} dk geç kalındı ve gecikme sınırı geçildi; bugünün bildirimi atlandı.")
                return 0

    text = format_morning_message(w, outs, items, late_min)
    if dry:
        print("-" * 50)
        print(text)
        return 0
    ok = send_telegram(token, owner, text)
    print("Mesaj gönderildi." if ok else "Mesaj gönderilemedi.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())