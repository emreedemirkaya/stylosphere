import pytest

from stylosphere import gemini_client
from stylosphere.gemini_client import GeminiClient, QuotaExceeded
from stylosphere.styles import load_styles
from stylosphere.wardrobe import Item, Tags, normalize_tags, slugify, style_report


def make_item(id, cat, styles, formality=1):
    return Item(id=id, file=f"wardrobe/x/{id}.jpg", category=cat, sha="x", type="t", color="siyah",
                pattern="duz", fit="regular", warmth=1, waterproof=False, seasons=["yaz"],
                formality=formality, styles=styles, description="")


def make_tags(**kw):
    base = dict(type="Tişört", color="Siyah", pattern="duz", fit="regular", warmth=1,
                waterproof=False, seasons=["yaz"], formality=1, styles=["spor"], description="")
    return Tags(**{**base, **kw})


def test_slugify_turkish():
    assert slugify("Eşofman_Siyah ÇÖĞŞ.jpg") == "esofman_siyah_cogs_jpg"
    assert slugify("kahverengi_gömelk") == "kahverengi_gomelk"


def test_normalize_clamps_and_filters():
    styles = load_styles()
    t = normalize_tags(make_tags(warmth=9, formality=0, pattern="xx", seasons=["yaz", "foo"],
                                 styles=["spor", "uydurma"]), styles)
    assert t.warmth == 5 and t.formality == 1 and t.pattern == "duz"
    assert t.seasons == ["yaz"] and t.styles == ["spor"]


def test_normalize_style_fallback_and_formal_not_sport():
    styles = load_styles()
    t = normalize_tags(make_tags(formality=4, styles=["spor"]), styles)
    assert "spor" not in t.styles and "resmi" in t.styles


def test_style_report_missing():
    styles = load_styles()
    items = [make_item("a", "ust", ["spor"]), make_item("b", "alt", ["spor"])]
    rep = style_report(items, styles)
    assert any("Üst 1/2" in m for m in rep["spor"])
    assert any("Ayakkabı 0/1" in m for m in rep["resmi"])


def test_usage_counter_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(gemini_client, "USAGE_FILE", tmp_path / "usage.json")
    c = GeminiClient(api_key="sahte", text_model="m", daily_limit=2)
    c._count_call()
    c._count_call()
    with pytest.raises(QuotaExceeded):
        c._count_call()