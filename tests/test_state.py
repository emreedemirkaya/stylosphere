from datetime import date, timedelta

from stylosphere.state import State


def test_set_get_persists(tmp_path):
    p = tmp_path / "s.json"
    State(p).set("city", "Çorlu")
    assert State(p).get("city") == "Çorlu"


def test_shown_resets_next_day(tmp_path):
    s = State(tmp_path / "s.json")
    d = date(2026, 11, 30)
    s.add_shown("spor", ["a", "b"], d)
    assert s.shown("spor", d) == [["a", "b"]]
    assert s.shown("spor", d + timedelta(days=1)) == []


def test_message_memory_is_capped(tmp_path):
    s = State(tmp_path / "s.json")
    for n in range(80):
        s.remember_message(n, "spor", ["a"])
    assert s.message(79) == {"style": "spor", "items": ["a"]}
    assert s.message(0) is None