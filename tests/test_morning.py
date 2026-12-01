from stylosphere.engine import Outfit
from stylosphere.fake_weather import make_weather
from stylosphere.morning import format_morning_message
from stylosphere.wardrobe import Item


def it(id, cat):
    return Item(id=id, file=f"wardrobe/x/{id}.jpg", category=cat, sha="x", type="parça", color="siyah",
                pattern="duz", fit="regular", warmth=1, waterproof=False, seasons=["yaz"],
                formality=1, styles=["spor"], description="")


def outfit(style, name, ids):
    return Outfit(style=style, style_name=name, city="Test", weather_text="x", item_ids=ids,
                  tips=["İpucu"], warnings=["Uyarı"])


def test_message_contains_weather_parts_and_late_note():
    w = make_weather(10)
    items = [it("a", "ust"), it("b", "alt")]
    text = format_morning_message(w, [outfit("spor", "Spor", ["a", "b"])], items, late_min=25)
    assert "Günaydın" in text and "Test:" in text
    assert "Üst: siyah parça" in text and "Alt: siyah parça" in text
    assert "25 dk" in text and "İpucu" in text


def test_same_style_outfits_are_numbered():
    w = make_weather(10)
    items = [it("a", "ust"), it("b", "alt")]
    outs = [outfit("spor", "Spor", ["a", "b"]), outfit("spor", "Spor", ["a", "b"])]
    text = format_morning_message(w, outs, items)
    assert "Spor 1" in text and "Spor 2" in text