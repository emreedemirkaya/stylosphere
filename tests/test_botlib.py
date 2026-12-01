from stylosphere.botlib import (format_caption, keyboard_layout, parse_time, resolve_style,
                                wardrobe_text)
from stylosphere.engine import Outfit
from stylosphere.styles import load_styles
from stylosphere.wardrobe import Item

STYLES = load_styles()


def it(id, cat, styles):
    return Item(id=id, file=f"wardrobe/x/{id}.jpg", category=cat, sha="x", type="parça", color="siyah",
                pattern="duz", fit="regular", warmth=1, waterproof=False, seasons=["yaz"],
                formality=1, styles=styles, description="")


def test_resolve_style():
    assert resolve_style("Yarı resmi", STYLES) == "yari_resmi"
    assert resolve_style("yari", STYLES) == "yari_resmi"
    assert resolve_style("resmi", STYLES) == "resmi"
    assert resolve_style("şık", STYLES) == "sik_davet"
    assert resolve_style("SPOR", STYLES) == "spor"
    assert resolve_style("s", STYLES) is None          # spor ve şık: belirsiz
    assert resolve_style("outdoor", STYLES) is None    # kapalı tarz
    assert resolve_style("", STYLES) is None


def test_parse_time():
    assert parse_time("08:00") == "08:00"
    assert parse_time("8:05") == "08:05"
    assert parse_time("8.30") == "08:30"
    assert parse_time("25:00") is None
    assert parse_time("abc") is None
    assert parse_time("") is None


def test_caption_is_trimmed_to_limit():
    o = Outfit(style="spor", style_name="Spor", city="Test", weather_text="Test: Kapalı, 10°C",
               item_ids=["a"], explanation="uzun açıklama " * 200, tips=["ipucu"], warnings=["uyarı"])
    text = format_caption(o, [it("a", "ust", ["spor"])])
    assert len(text) <= 1000 and text.endswith("…")


def test_keyboard_layout():
    rows = keyboard_layout(STYLES, current="spor")
    labels = [t for row in rows for t, _ in row]
    assert "Şık" in labels and "• Spor" in labels and "Başka kombin" in labels and "Giydim ✅" in labels
    worn = [t for row in keyboard_layout(STYLES, current="spor", worn=True) for t, _ in row]
    assert "Giydim ✅" not in worn
    assert all(len(d.encode()) <= 64 for row in rows for _, d in row)


def test_wardrobe_text():
    text = wardrobe_text([it("a", "ust", ["spor"]), it("b", "alt", ["spor"])], STYLES)
    assert "Gardırop: 2 parça" in text and "Eksikler:" in text