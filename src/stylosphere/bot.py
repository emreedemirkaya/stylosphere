from __future__ import annotations

import asyncio
import logging
import os
import sys
import time
from datetime import datetime
from functools import wraps
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes

from stylosphere.botlib import (HELP_TEXT, format_caption, keyboard_layout, parse_time,
                                resolve_style, styles_text, wardrobe_text)
from stylosphere.card import build_card, ensure_avatar_cutout, next_output_path
from stylosphere.config import ROOT, load_settings
from stylosphere.engine import Outfit, generate_daily_bundle, generate_outfits
from stylosphere.gemini_client import GeminiClient
from stylosphere.history import History
from stylosphere.schedule import is_due, late_minutes
from stylosphere.state import State
from stylosphere.styles import load_styles
from stylosphere.wardrobe import Item, load_db, slugify
from stylosphere.weather import WeatherError, get_weather, search_places

log = logging.getLogger("stylosphere.bot")
WEATHER_TTL = 30 * 60           # saniye: hava durumu önbellek süresi
TICK_SECONDS = 60               # sabah bildirimi kontrol aralığı
ON_WORDS = {"ac", "acik", "on", "evet"}
OFF_WORDS = {"kapat", "kapa", "kapali", "off", "hayir"}


# ---------------------------------------------------------------- yardımcılar
def _bd(context: ContextTypes.DEFAULT_TYPE) -> dict:
    return context.application.bot_data


def is_owner(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    owner = _bd(context).get("owner_id")
    user = update.effective_user
    return bool(owner and user and user.id == owner)


def owner_only(fn):
    @wraps(fn)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not is_owner(update, context):
            user = update.effective_user
            owner = _bd(context).get("owner_id")
            if owner is None:
                log.warning("TELEGRAM_OWNER_ID tanımsız veya geçersiz; komut reddedildi (kullanıcı id: %s). "
                            ".env değerini kontrol et.", user.id if user else "?")
            else:
                log.warning("Yetkisiz erişim denemesi (kullanıcı id: %s, sahip id: %s)",
                            user.id if user else "?", owner)
            return None
        return await fn(update, context)
    return wrapper


def _markup(styles, current: str | None, worn: bool = False) -> InlineKeyboardMarkup:
    rows = keyboard_layout(styles, current, worn)
    return InlineKeyboardMarkup([[InlineKeyboardButton(t, callback_data=d) for t, d in row] for row in rows])


def _default_style(bd: dict) -> str:
    key = bd["state"].get("default_style") or bd["settings"].default_style
    return key if key in bd["styles"] else next(iter(bd["styles"]))


def _transit(bd: dict) -> bool:
    return bool(bd["state"].get("public_transport", bd["settings"].public_transport))


async def _resolve_or_reply(update: Update, context: ContextTypes.DEFAULT_TYPE, fallback: str | None):
    """Komut argümanından tarzı çözer; argüman yoksa fallback döner; tanınmazsa kullanıcıya söyler."""
    styles = _bd(context)["styles"]
    if not context.args:
        return fallback
    key = resolve_style(" ".join(context.args), styles)
    if key is None:
        await update.message.reply_text("Bu tarzı tanıyamadım. Mevcut tarzlar:\n" + styles_text(styles))
    return key


async def _weather(bd: dict):
    settings, state = bd["settings"], bd["state"]
    city = state.get("city", settings.city)
    region = state.get("region", settings.region)
    lat = state.get("latitude", settings.latitude)
    lon = state.get("longitude", settings.longitude)
    key = (city, lat, lon)
    cached = bd.get("weather")
    if cached and cached["key"] == key and time.monotonic() - cached["t"] < WEATHER_TTL:
        return cached["w"]
    w = await get_weather(city, region, settings.country_code, settings.timezone, lat, lon)
    bd["weather"] = {"key": key, "t": time.monotonic(), "w": w}
    return w


# ---------------------------------------------------------------- kombin gönderme
async def send_outfit(context: ContextTypes.DEFAULT_TYPE, chat_id: int, outfit: Outfit,
                      items: list[Item], style_key: str):
    """Kartı çizer, fotoğraf + açıklama + butonlarla gönderir ve durumu kaydeder."""
    bd = _bd(context)
    styles, state, bot = bd["styles"], bd["state"], context.bot
    card = None
    try:
        card = await asyncio.to_thread(build_card, outfit, items, next_output_path(style_key), bd.get("avatar"))
    except Exception:
        log.exception("Kart üretilemedi, yalnızca metin gönderilecek")
    caption = format_caption(outfit, items)
    markup = _markup(styles, style_key)
    if card:
        with open(card, "rb") as f:
            msg = await bot.send_photo(chat_id, photo=f, caption=caption, reply_markup=markup)
    else:
        msg = await bot.send_message(chat_id, caption, reply_markup=markup)
    state.add_shown(style_key, outfit.item_ids)
    state.remember_message(msg.message_id, style_key, outfit.item_ids)
    state.set("last_style", style_key)
    log.info("Kombin gönderildi: %s (%s, kaynak: %s)", style_key, ",".join(outfit.item_ids), outfit.source)
    return msg


async def deliver(context: ContextTypes.DEFAULT_TYPE, chat_id: int, style_key: str) -> None:
    """hava -> tarz -> kombin -> kart -> mesaj. /kombin, /alternatif ve butonlar bunu kullanır."""
    bd = _bd(context)
    settings, styles, state, bot = bd["settings"], bd["styles"], bd["state"], context.bot
    status = await bot.send_message(chat_id, "Kombinini hazırlıyorum…")
    try:
        async with bd["lock"]:
            try:
                w = await _weather(bd)
            except WeatherError as e:
                log.warning("Hava durumu alınamadı: %s", e)
                await bot.send_message(chat_id, "Hava durumunu alamadım, birazdan tekrar dene.")
                return
            items = await asyncio.to_thread(load_db)
            if not items:
                await bot.send_message(chat_id, "Gardırobun boş görünüyor. Önce parçaları etiketlemen lazım.")
                return
            shown = state.shown(style_key)
            transit = _transit(bd)
            t0 = time.monotonic()
            outs = await asyncio.to_thread(lambda: generate_outfits(
                items, style_key, styles, w, count=1, client=bd.get("client"), history=History(),
                exclude=shown, history_days=settings.history_days, transit=transit))
            outfit = outs[0]
            log.info("Kombin üretimi %.1f sn sürdü (kaynak: %s)", time.monotonic() - t0, outfit.source)
            if not outfit.item_ids:
                await bot.send_message(chat_id, outfit.explanation)
                return
        await send_outfit(context, chat_id, outfit, items, style_key)
    finally:
        try:
            await status.delete()
        except Exception:
            pass


# ---------------------------------------------------------------- sabah paketi
async def send_morning(context: ContextTypes.DEFAULT_TYPE, chat_id: int, late_min: int = 0,
                       mark: bool = True) -> bool:
    """daily_bundle'daki kombinleri gönderir. mark=True ise ilk başarılı gönderimde günü 'gönderildi' yazar."""
    bd = _bd(context)
    settings, styles, state = bd["settings"], bd["styles"], bd["state"]
    today = datetime.now(ZoneInfo(settings.timezone)).date().isoformat()
    async with bd["lock"]:
        try:
            w = await _weather(bd)
        except WeatherError as e:
            log.warning("Sabah bildirimi: hava durumu alınamadı (%s), sonra tekrar denenecek", e)
            return False
        items = await asyncio.to_thread(load_db)
        if not items:
            log.warning("Sabah bildirimi: gardırop boş")
            return False
        transit = _transit(bd)
        t0 = time.monotonic()
        outs = await asyncio.to_thread(lambda: generate_daily_bundle(
            items, styles, settings.daily_bundle, w, client=bd.get("client"), history=History(),
            transit=transit))
        log.info("Sabah paketi %.1f sn'de üretildi (%d kombin)", time.monotonic() - t0, len(outs))
    outs = [o for o in outs if o.item_ids]
    if not outs:
        log.warning("Sabah bildirimi: hiç kombin üretilemedi")
        return False
    greeting = "Günaydın! ☀️ Bugünün kombinleri geliyor."
    if late_min >= 10:
        greeting += f"\n(Bildirim saatim geçmişti, {late_min} dk gecikmeyle gönderiyorum.)"
    await context.bot.send_message(chat_id, greeting)
    sent = 0
    for o in outs:
        try:
            await send_outfit(context, chat_id, o, items, o.style)
            sent += 1
            if mark and sent == 1:
                state.set("last_sent", today)
        except Exception:
            log.exception("Sabah kombini gönderilemedi (%s)", o.style)
    return sent > 0


async def morning_tick(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Her dakika çalışır; sabah paketinin gönderilme zamanı geldiyse gönderir."""
    bd = _bd(context)
    owner = bd.get("owner_id")
    if not owner or bd.get("morning_running") or not bd["settings"].morning_enabled:
        return
    settings, state = bd["settings"], bd["state"]
    now = datetime.now(ZoneInfo(settings.timezone))
    notify = state.get("notify_time", settings.notify_time)
    raw = state.get("last_attempt")
    try:
        last_attempt = datetime.fromisoformat(raw) if raw else None
    except ValueError:
        last_attempt = None
    if not is_due(now, notify, state.get("last_sent"), settings.morning_late_until, last_attempt):
        return
    bd["morning_running"] = True
    try:
        state.set("last_attempt", now.isoformat())
        log.info("Sabah bildirimi zamanı geldi (saat %s, %d dk gecikme)", notify, late_minutes(now, notify))
        ok = await send_morning(context, owner, late_minutes(now, notify), mark=True)
        log.info("Sabah bildirimi %s", "gönderildi" if ok else "gönderilemedi, 10 dk sonra tekrar denenecek")
    except Exception:
        log.exception("Sabah bildirimi hatası")
    finally:
        bd["morning_running"] = False


# ---------------------------------------------------------------- komutlar
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    owner = _bd(context).get("owner_id")
    user = update.effective_user
    if owner is None:
        await update.message.reply_text(
            f"Merhaba! Senin chat ID'n: {user.id}\n\n"
            f".env dosyasına TELEGRAM_OWNER_ID={user.id} satırını ekleyip botu yeniden başlat.")
        return
    if user.id != owner:
        log.warning("Yetkisiz /start denemesi (kullanıcı id: %s)", user.id)
        return
    await update.message.reply_text(
        f"Merhaba! Ben Stylosphere. Chat ID'n: {user.id}\n"
        "Anlık kombin için /kombin, komutlar için /yardim.")


@owner_only
async def cmd_yardim(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(HELP_TEXT)


@owner_only
async def cmd_kombin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    key = await _resolve_or_reply(update, context, _default_style(_bd(context)))
    if key:
        await deliver(context, update.effective_chat.id, key)


@owner_only
async def cmd_alternatif(update: Update, context: ContextTypes.DEFAULT_TYPE):
    bd = _bd(context)
    last = bd["state"].get("last_style")
    key = await _resolve_or_reply(update, context, last if last in bd["styles"] else _default_style(bd))
    if key:
        await deliver(context, update.effective_chat.id, key)


@owner_only
async def cmd_sabah(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Sabah paketini hemen gönderir (deneme). Günlük gönderim kaydını etkilemez."""
    bd = _bd(context)
    if bd.get("morning_running"):
        await update.message.reply_text("Sabah paketi şu an hazırlanıyor, biraz bekle.")
        return
    status = await update.message.reply_text("Sabah paketini hazırlıyorum…")
    bd["morning_running"] = True
    try:
        ok = await send_morning(context, update.effective_chat.id, 0, mark=False)
        if not ok:
            await update.message.reply_text("Sabah paketini oluşturamadım, ayrıntı log dosyasında.")
    finally:
        bd["morning_running"] = False
        try:
            await status.delete()
        except Exception:
            pass


@owner_only
async def cmd_tarzlar(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Tarzlar:\n" + styles_text(_bd(context)["styles"]))


@owner_only
async def cmd_tarz(update: Update, context: ContextTypes.DEFAULT_TYPE):
    bd = _bd(context)
    if not context.args:
        current = bd["styles"][_default_style(bd)].name
        await update.message.reply_text(
            f"Varsayılan tarz: {current}\nDeğiştirmek için: /tarz <ad>\n\n" + styles_text(bd["styles"]))
        return
    key = await _resolve_or_reply(update, context, None)
    if key:
        bd["state"].set("default_style", key)
        await update.message.reply_text(f"Varsayılan tarz: {bd['styles'][key].name}")


@owner_only
async def cmd_sehir(update: Update, context: ContextTypes.DEFAULT_TYPE):
    bd = _bd(context)
    settings, state = bd["settings"], bd["state"]
    text = " ".join(context.args).strip()
    if not text:
        city, region = state.get("city", settings.city), state.get("region", settings.region)
        await update.message.reply_text(f"Şehir: {city}, {region}\nDeğiştirmek için: /sehir <ad> "
                                        f"(örn. /sehir Çorlu, Tekirdağ)")
        return
    name, _, region = text.partition(",")
    try:
        places = await search_places(name.strip(), region.strip(), settings.country_code)
    except WeatherError:
        await update.message.reply_text("Şehir aramasını yapamadım, birazdan tekrar dene.")
        return
    if not places:
        await update.message.reply_text(f"'{name.strip()}' adında bir şehir bulamadım.")
        return
    p = places[0]
    state.set_many({"city": p.name, "region": p.admin1, "latitude": p.latitude, "longitude": p.longitude})
    bd.pop("weather", None)
    others = [f"{x.name} ({x.admin1})" for x in places[1:4]]
    extra = ("\nBaşka eşleşmeler: " + ", ".join(others) + "\nYanlışsa il adını ekle: /sehir ad, il") if others else ""
    await update.message.reply_text(f"Şehir: {p.name}, {p.admin1} olarak ayarlandı.{extra}")


@owner_only
async def cmd_saat(update: Update, context: ContextTypes.DEFAULT_TYPE):
    bd = _bd(context)
    if not context.args:
        t = bd["state"].get("notify_time", bd["settings"].notify_time)
        await update.message.reply_text(f"Sabah bildirim saati: {t}\nDeğiştirmek için: /saat 08:00")
        return
    t = parse_time(" ".join(context.args))
    if not t:
        await update.message.reply_text("Saati HH:MM biçiminde yaz (örn. /saat 08:00).")
        return
    bd["state"].set("notify_time", t)
    await update.message.reply_text(
        f"Sabah bildirim saati {t} olarak kaydedildi. Bildirim her gün bu saatte gelir "
        f"(bugün zaten gönderildiyse yarından itibaren geçerli olur).")


@owner_only
async def cmd_gardirop(update: Update, context: ContextTypes.DEFAULT_TYPE):
    bd = _bd(context)
    items = await asyncio.to_thread(load_db)
    await update.message.reply_text(wardrobe_text(items, bd["styles"]))


@owner_only
async def cmd_toplutasima(update: Update, context: ContextTypes.DEFAULT_TYPE):
    bd = _bd(context)
    state, settings = bd["state"], bd["settings"]
    arg = slugify(" ".join(context.args))
    if arg in ON_WORDS:
        state.set("public_transport", True)
    elif arg in OFF_WORDS:
        state.set("public_transport", False)
    now = state.get("public_transport", settings.public_transport)
    await update.message.reply_text(
        f"Toplu taşıma ipuçları: {'açık' if now else 'kapalı'}\n"
        "Değiştirmek için: /toplutasima aç  veya  /toplutasima kapat\n"
        "(Spor tarzında hiçbir zaman gösterilmez; sadece soğukta gösterilir.)")


# ---------------------------------------------------------------- butonlar
async def on_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_owner(update, context):
        log.warning("Yetkisiz buton denemesi (kullanıcı id: %s)", q.from_user.id if q else "?")
        if q:
            await q.answer()
        return
    bd = _bd(context)
    styles, state = bd["styles"], bd["state"]
    data = q.data or ""
    if data.startswith("s:") and data[2:] in styles:
        await q.answer()
        await deliver(context, q.message.chat_id, data[2:])
    elif data == "w":
        info = state.message(q.message.message_id)
        if not info:
            await q.answer("Bu kombini hatırlamıyorum.", show_alert=True)
            return
        History().add(info["style"], info["items"])
        await q.answer("Kaydettim, 7 gün tekrar önermem.")
        await q.edit_message_reply_markup(reply_markup=_markup(styles, info["style"], worn=True))
    else:
        await q.answer()


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE):
    log.error("Beklenmeyen hata", exc_info=context.error)
    owner = _bd(context).get("owner_id")
    if owner and isinstance(update, Update) and update.effective_user and update.effective_user.id == owner:
        try:
            await context.bot.send_message(owner, "Bir şeyler ters gitti, ayrıntı log dosyasında. "
                                                  "Biraz sonra tekrar dene.")
        except Exception:
            pass


# ---------------------------------------------------------------- başlatma
COMMANDS = [
    ("kombin", "Anlık kombin (/kombin spor)"), ("alternatif", "Aynı hava için başka kombin"),
    ("sabah", "Sabah paketini şimdi gönder (deneme)"),
    ("tarzlar", "Tarz listesi"), ("tarz", "Varsayılan tarzı değiştir"), ("sehir", "Şehri değiştir"),
    ("saat", "Sabah bildirim saati"), ("toplutasima", "Toplu taşıma ipuçları aç/kapat"),
    ("gardirop", "Gardırop özeti ve eksikler"), ("yardim", "Komut listesi"),
]


async def post_init(app: Application) -> None:
    await app.bot.set_my_commands([BotCommand(c, d) for c, d in COMMANDS])
    try:
        app.bot_data["avatar"] = await asyncio.to_thread(ensure_avatar_cutout)
    except Exception:
        log.exception("Avatar hazırlanamadı, kartlar avatarsız üretilecek")
        app.bot_data["avatar"] = None
    if app.bot_data.get("owner_id") is None:
        log.warning("TELEGRAM_OWNER_ID boş: KURULUM MODU. Bota /start yazıp chat ID'ni al, .env'ye ekle.")
    else:
        log.info("Sahip id: %s (yalnızca bu hesap komut verebilir)", app.bot_data["owner_id"])
        st, s = app.bot_data["state"], app.bot_data["settings"]
        if not s.morning_enabled:
            log.info("Sabah bildirimi yerel botta kapalı (GitHub Actions gönderiyor); /sabah ile deneyebilirsin.")
        else:
            log.info("Sabah bildirimi: her gün %s (%s), en geç %s'e kadar gecikmeli gönderilir; son gönderim: %s",
                     st.get("notify_time", s.notify_time), s.timezone, s.morning_late_until,
                     st.get("last_sent", "hiç"))


def setup_logging() -> None:
    (ROOT / "logs").mkdir(exist_ok=True)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.StreamHandler(), logging.FileHandler(ROOT / "logs" / "stylosphere.log", encoding="utf-8")])
    # httpx isteklerin adresini (bot token'ı dahil) INFO seviyesinde yazar; log'a sızmasın diye kısıyoruz
    for noisy in ("httpx", "httpcore", "apscheduler"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def _make_client() -> GeminiClient | None:
    try:
        return GeminiClient()
    except Exception as e:
        log.warning("Gemini istemcisi kurulamadı, yalnızca kural motoru kullanılacak: %s", e)
        return None


def main() -> None:
    load_dotenv(ROOT / ".env")
    setup_logging()
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        sys.exit("TELEGRAM_BOT_TOKEN .env dosyasında boş.")
    raw_owner = os.environ.get("TELEGRAM_OWNER_ID", "").strip()
    app = Application.builder().token(token).post_init(post_init).build()
    app.bot_data.update(
        owner_id=int(raw_owner) if raw_owner.isdigit() else None,
        settings=load_settings(), styles=load_styles(), state=State(),
        lock=asyncio.Lock(), client=_make_client())
    for name, fn in [("start", cmd_start), ("yardim", cmd_yardim), ("kombin", cmd_kombin),
                     ("alternatif", cmd_alternatif), ("sabah", cmd_sabah), ("tarzlar", cmd_tarzlar),
                     ("tarz", cmd_tarz), ("sehir", cmd_sehir), ("saat", cmd_saat),
                     ("gardirop", cmd_gardirop), ("toplutasima", cmd_toplutasima)]:
        app.add_handler(CommandHandler(name, fn))
    app.add_handler(CallbackQueryHandler(on_button))
    app.add_error_handler(on_error)
    if app.job_queue is None:
        sys.exit("JobQueue yok: pip install \"python-telegram-bot[job-queue]\" komutunu çalıştır.")
    app.job_queue.run_repeating(morning_tick, interval=TICK_SECONDS, first=10, name="morning")
    log.info("Bot başlıyor (long polling)...")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()