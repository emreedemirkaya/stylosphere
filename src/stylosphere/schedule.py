from __future__ import annotations

from datetime import datetime, time, timedelta

RETRY_MINUTES = 10          # başarısız denemeden sonra tekrar deneme aralığı


def _parse(hhmm: str) -> time:
    h, m = hhmm.split(":")
    return time(int(h), int(m))


def target_time(now: datetime, notify_time: str) -> datetime:
    return datetime.combine(now.date(), _parse(notify_time), tzinfo=now.tzinfo)


def is_due(now: datetime, notify_time: str, last_sent: str | None, late_until: str = "22:00",
           last_attempt: datetime | None = None, retry_minutes: int = RETRY_MINUTES) -> bool:
    """Bugünkü sabah bildirimi şimdi gönderilmeli mi?
    now: saat dilimli (tz-aware) şu an; last_sent: 'YYYY-MM-DD' ya da None."""
    if last_sent == now.date().isoformat():
        return False                                   # bugün zaten gönderildi
    target = target_time(now, notify_time)
    if now < target:
        return False                                   # henüz saati gelmedi
    cutoff = datetime.combine(now.date(), _parse(late_until), tzinfo=now.tzinfo)
    if cutoff <= target:                               # geçersiz sınır: gün sonuna kadar
        cutoff = datetime.combine(now.date(), time(23, 59), tzinfo=now.tzinfo)
    if now > cutoff:
        return False                                   # çok geç, bugünü atla
    if last_attempt and now - last_attempt < timedelta(minutes=retry_minutes):
        return False                                   # az önce denendi
    return True


def late_minutes(now: datetime, notify_time: str) -> int:
    """Bildirim saatinden bu yana geçen dakika (negatifse 0)."""
    return max(0, int((now - target_time(now, notify_time)).total_seconds() // 60))