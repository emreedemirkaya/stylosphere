from PIL import Image

from stylosphere.card import _remove_white_bg, build_card
from stylosphere.engine import Outfit
from stylosphere.wardrobe import Item


def it(id, cat, color="siyah"):
    return Item(id=id, file=f"wardrobe/x/{id}.jpg", category=cat, sha="x", type="parça", color=color,
                pattern="duz", fit="regular", warmth=1, waterproof=False, seasons=["yaz"],
                formality=1, styles=["spor"], description="")


def blob(color, size=(200, 300)):
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    img.paste(Image.new("RGBA", (size[0] - 40, size[1] - 40), color + (255,)), (20, 20))
    return img


def make_outfit(ids, warnings=None, tips=None):
    return Outfit(style="spor", style_name="Spor", city="Test", weather_text="Test: Kapalı, 10°C (hissedilen 8°C)",
                  item_ids=ids, explanation="x", tips=tips or [], warnings=warnings or [])


def test_card_built_with_avatar_and_items(tmp_path):
    items = [it("a", "ust"), it("b", "alt"), it("c", "ayakkabi"), it("d", "mont"), it("e", "aksesuar")]
    cut = tmp_path / "cutouts"
    cut.mkdir()
    for i in items:
        blob((30, 30, 120)).save(cut / f"{i.id}.png")
    out = build_card(make_outfit([i.id for i in items], warnings=["Test uyarısı"]), items,
                     tmp_path / "kart.png", avatar=blob((200, 150, 100), (300, 800)), cutout_dir=cut)
    assert out.exists() and Image.open(out).size == (1080, 1350)


def test_card_without_avatar_and_two_items(tmp_path):
    items = [it("a", "ust"), it("b", "alt")]
    cut = tmp_path / "cutouts"
    cut.mkdir()
    for i in items:
        blob((90, 90, 90)).save(cut / f"{i.id}.png")
    out = build_card(make_outfit(["a", "b"], tips=["Test ipucu"]), items, tmp_path / "k.png",
                     avatar=None, cutout_dir=cut)
    assert out.exists()


def test_white_background_removed_and_cropped():
    img = Image.new("RGB", (300, 300), (255, 255, 255))
    img.paste(Image.new("RGB", (100, 120), (200, 20, 20)), (100, 90))
    cut = _remove_white_bg(img)
    assert cut.size == (100, 120)
    assert cut.getpixel((50, 60))[3] == 255