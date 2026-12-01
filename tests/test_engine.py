import re
from datetime import date, timedelta

from stylosphere.engine import GeminiOutfit, GeminiPick, generate_outfits
from stylosphere.fake_weather import make_weather
from stylosphere.history import History
from stylosphere.styles import load_styles
from stylosphere.wardrobe import Item

STYLES = load_styles()


def it(id, cat, styles, formality=1, warmth=1, color="siyah", fit="regular", waterproof=False, type_="parça"):
    return Item(id=id, file=f"wardrobe/x/{id}.jpg", category=cat, sha="x", type=type_, color=color,
                pattern="duz", fit=fit, warmth=warmth, waterproof=waterproof, seasons=["yaz"],
                formality=formality, styles=styles, description="")


def wardrobe():
    return [
        it("tee", "ust", ["spor", "gunluk"], 1, 1),
        it("shirt", "ust", ["yari_resmi", "sik_davet", "gunluk"], 3, 2, color="beyaz"),
        it("sweat", "ust", ["gunluk"], 2, 3, color="gri"),
        it("shorts", "alt", ["spor", "gunluk"], 1, 1),
        it("chino", "alt", ["yari_resmi", "gunluk"], 3, 2, color="lacivert"),
        it("jeans", "alt", ["gunluk", "yari_resmi"], 2, 3, color="mavi"),
        it("track", "alt", ["spor", "gunluk"], 1, 3),
        it("runner", "ayakkabi", ["spor", "gunluk"], 1, 2, color="gri"),
        it("loafer", "ayakkabi", ["yari_resmi", "sik_davet", "gunluk"], 3, 2, color="kahverengi"),
        it("wind", "ceket", ["spor", "gunluk"], 1, 2, waterproof=True),
        it("blazer", "ceket", ["yari_resmi", "sik_davet"], 3, 3, color="lacivert"),
        it("parka", "mont", ["gunluk", "spor"], 2, 5, waterproof=True),
        it("beanie", "aksesuar", ["gunluk", "spor"], 1, 4, type_="bere"),
    ]


def run(style, w, items=None, **kw):
    return generate_outfits(items or wardrobe(), style, STYLES, w, use_cache=False, **kw)


def test_hot_day_light_clothes_no_outer():
    o = run("gunluk", make_weather(30, uv=8, code=0))[0]
    assert not {"wind", "blazer", "parka"} & set(o.item_ids)
    assert "tee" in o.item_ids                       # sıcakta sadece 1 sıcaklık seviyeli üst


def test_cold_day_coat_and_beanie():
    o = run("gunluk", make_weather(3))[0]
    assert "parka" in o.item_ids and "beanie" in o.item_ids


def test_cold_day_without_coat_warns():
    items = [i for i in wardrobe() if i.id != "parka"]
    o = run("gunluk", make_weather(3), items=items)[0]
    assert any("mont" in m for m in o.warnings)


def test_rain_prefers_waterproof_and_warns_shoes():
    o = run("gunluk", make_weather(12, rain=True))[0]
    assert "wind" in o.item_ids
    assert any("su geçirmez ayakkabı" in m for m in o.warnings)


def test_formal_style_without_formal_items_warns_and_never_uses_sport():
    o = run("resmi", make_weather(20))[0]
    assert o.warnings
    by_id = {i.id: i for i in wardrobe()}
    assert all("spor" not in by_id[i].styles for i in o.item_ids)


def test_no_repeat_outfit_within_7_days():
    h = History(path=None)
    day0 = date(2026, 11, 1)
    seen = []
    for n in range(7):
        d = day0 + timedelta(days=n)
        o = run("gunluk", make_weather(20), history=h, today=d)[0]
        assert frozenset(o.item_ids) not in seen
        seen.append(frozenset(o.item_ids))
        h.add("gunluk", o.item_ids, d)


class BadClient:
    def generate(self, contents, schema=None, **kw):
        return GeminiPick(outfits=[GeminiOutfit(item_ids=["uydurma_1", "uydurma_2"],
                                                explanation="x", tips=["y"])])


class GoodClient:
    def generate(self, contents, schema=None, **kw):
        k1 = next(line for line in contents[0].splitlines() if line.startswith("K1:"))
        ids = re.findall(r": ([a-z0-9_]+) \(", k1)
        return GeminiPick(outfits=[GeminiOutfit(item_ids=ids, explanation="Güzel kombin.", tips=["Püf."])])


def test_gemini_invalid_ids_fall_back_to_rules():
    o = run("gunluk", make_weather(20), client=BadClient())[0]
    valid = {i.id for i in wardrobe()}
    assert o.source == "rules" and set(o.item_ids) <= valid


def test_gemini_valid_choice_is_used():
    o = run("gunluk", make_weather(20), client=GoodClient())[0]
    assert o.source == "gemini" and o.explanation == "Güzel kombin."

def test_cold_formal_style_uses_sporty_coat_with_warning():
    o = run("sik_davet", make_weather(3))[0]
    assert "parka" in o.item_ids
    assert any("mont" in m.lower() for m in o.warnings)


def test_sport_windy_without_windbreaker_warns():
    items = [i for i in wardrobe() if i.id != "wind"]
    o = run("spor", make_weather(15, wind=45), items=items)[0]
    assert any("rüzgarlık" in m for m in o.warnings)

def test_rules_fallback_avoids_gemini_pick_core():
    # GoodClient tek kombin döndürür; ikincisini kural motoru tamamlar ve farklı üst/alt seçmeli
    outs = run("gunluk", make_weather(20), client=GoodClient(), count=2)
    assert [o.source for o in outs] == ["gemini", "rules"]
    by_id = {i.id: i for i in wardrobe()}

    def core(o):
        return {i for i in o.item_ids if by_id[i].category in ("ust", "alt")}

    assert core(outs[0]) != core(outs[1])

def test_transit_tip_when_cold():
    o = run("gunluk", make_weather(3), transit=True)[0]
    assert any("toplu taşıma" in t.lower() for t in o.tips)


def test_no_transit_tip_when_off_or_warm():
    off = run("gunluk", make_weather(3))[0]
    warm = run("gunluk", make_weather(20), transit=True)[0]
    assert not any("toplu taşıma" in t.lower() for t in off.tips + warm.tips)

def test_cold_formal_never_picks_thin_jacket_when_coat_exists():
    outs = run("yari_resmi", make_weather(1), count=2)
    by_id = {i.id: i for i in wardrobe()}
    for o in outs:
        assert "parka" in o.item_ids
        assert not any(by_id[i].category == "ceket" for i in o.item_ids)

def test_no_transit_tip_for_sport():
    o = run("spor", make_weather(3), transit=True)[0]
    assert not any("toplu taşıma" in t.lower() for t in o.tips)


def test_rain_warning_mentions_hours():
    o = run("gunluk", make_weather(12, rain=True))[0]
    assert any("08:00" in m for m in o.warnings)

def test_variety_seed_is_deterministic_and_varies_by_day():
    first = run("gunluk", make_weather(20), variety_seed="2026-12-01")[0].item_ids
    again = run("gunluk", make_weather(20), variety_seed="2026-12-01")[0].item_ids
    assert first == again
    picks = {frozenset(run("gunluk", make_weather(20), variety_seed=f"2026-12-{d:02d}")[0].item_ids)
             for d in range(1, 13)}
    assert len(picks) > 1


def test_no_variety_seed_keeps_old_behavior():
    a = run("gunluk", make_weather(20))[0].item_ids
    b = run("gunluk", make_weather(20))[0].item_ids
    assert a == b