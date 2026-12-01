from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from stylosphere.schedule import is_due, late_minutes

TZ = ZoneInfo("Europe/Istanbul")


def at(h, m=0):
    return datetime(2026, 12, 1, h, m, tzinfo=TZ)


def test_not_due_before_time():
    assert not is_due(at(7, 59), "08:00", None)


def test_due_at_and_after_time():
    assert is_due(at(8, 0), "08:00", None)
    assert is_due(at(9, 30), "08:00", None)          # bilgisayar geç açıldı: gecikmeli gönder


def test_not_due_if_already_sent_today():
    assert not is_due(at(8, 5), "08:00", "2026-12-01")
    assert is_due(at(8, 5), "08:00", "2026-11-30")   # dünkü kayıt bugünü engellemez


def test_not_due_after_late_cutoff():
    assert not is_due(at(22, 30), "08:00", None, late_until="22:00")
    assert is_due(at(21, 59), "08:00", None, late_until="22:00")


def test_retry_spacing():
    now = at(8, 5)
    assert not is_due(now, "08:00", None, last_attempt=now - timedelta(minutes=3))
    assert is_due(now, "08:00", None, last_attempt=now - timedelta(minutes=11))


def test_invalid_cutoff_means_end_of_day():
    assert is_due(at(20, 0), "21:00" if False else "08:00", None, late_until="07:00")


def test_late_minutes():
    assert late_minutes(at(9, 15), "08:00") == 75
    assert late_minutes(at(7, 0), "08:00") == 0