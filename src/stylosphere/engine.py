"""Kombin motoru.

Akış: hava -> ihtiyaçlar (compute_needs) -> tarza göre parça havuzu (_pool/_slot)
      -> tüm kombinleri üret ve puanla (_score) -> son 7 günü ele
      -> Gemini aday listesinden seçer (geçersizse) -> yedek kural motoru.
"""
from __future__ import annotations

import hashlib
import itertools
import json
from dataclasses import dataclass
from datetime import date

from pydantic import BaseModel

from stylosphere.config import ROOT
from stylosphere.history import History
from stylosphere.styles import Style
from stylosphere.wardrobe import CATEGORY_LABELS, Item
from stylosphere.weather import WeatherSummary

CACHE_FILE = ROOT / "data" / "outfit_cache.json"
SHORTLIST_SIZE = 8                      # Gemini'ye gösterilecek aday sayısı
TRANSIT_BELOW = 12                      # bu hissedilen sıcaklığın altında toplu taşıma ipucu verilir
PATTERNED = {"cizgili", "kareli", "desenli"}
NEUTRAL_WORDS = ("siyah", "beyaz", "gri", "antrasit", "lacivert", "ekru", "bej",
                 "kahverengi", "krem", "mavi")
WARM_WORDS = ("kahverengi", "bej", "ekru", "krem", "hardal", "camel", "turuncu", "bordo", "kırmızı", "sarı")
COOL_WORDS = ("mavi", "lacivert", "gri", "antrasit", "yeşil", "mor")
WARM_ACCESSORIES = ("bere", "atkı", "atki", "eldiven")
POSSESSIVE = {"mont": "montun", "ceket": "ceketin"}

STYLE_TIPS = {
    "spor": "Isındığında üstteki katmanı çıkar, antrenman sonrası hemen tekrar giy.",
    "gunluk": "Rahat parçaları tek bir nötr renk ailesinde tut, kombin kendiliğinden toplu görünür.",
    "yari_resmi": "Üstün temiz ve ütülü, ayakkabın sade ve bakımlı olsun; tek vurgu yeter.",
    "resmi": "Kemer ve ayakkabı rengini eşleştir, paleti iki renkle sınırla.",
    "sik_davet": "Tek bir vurgu parçası seç, geri kalanı sade tut.",
}


# ---------------------------------------------------------------- modeller
class Needs(BaseModel):
    temp: float                 # tarz payı eklenmiş etkin sıcaklık
    feels: float                # gerçek hissedilen ortalama
    top_max_warmth: int
    bottom_max_warmth: int
    top_target: float
    outer: str | None           # "ceket" | "mont" | None
    outer_optional: bool = False
    warm_accessory: bool = False
    rain: bool = False
    windy: bool = False
    sun: bool = False
    layer: bool = False         # gün içi fark büyük: çıkarılabilir katman
    transit: bool = False       # soğukta toplu taşıma: terlemeye karşı ipucu
    rain_when: str = ""         # örn. "14:00–17:00" (yağış beklenen saatler)


class Outfit(BaseModel):
    style: str
    style_name: str
    city: str
    weather_text: str
    item_ids: list[str]
    explanation: str = ""
    tips: list[str] = []
    warnings: list[str] = []
    source: str = "rules"       # "gemini" | "rules"


class GeminiOutfit(BaseModel):
    item_ids: list[str]
    explanation: str
    tips: list[str]


class GeminiPick(BaseModel):
    outfits: list[GeminiOutfit]


@dataclass
class Combo:
    items: list[Item]
    score: float = 0.0

    @property
    def ids(self) -> frozenset:
        return frozenset(i.id for i in self.items)

    @property
    def core(self) -> set:
        return {i.id for i in self.items if i.category in ("ust", "alt")}


# ---------------------------------------------------------------- hava ihtiyaçları
def _when(needs: Needs) -> str:
    """Uyarılarda kullanılan saat bilgisi: ' (14:00–17:00 arası)' ya da boş metin."""
    return f" ({needs.rain_when} arası)" if needs.rain_when else ""


def compute_needs(w: WeatherSummary, style: Style, transit: bool = False) -> Needs:
    t = w.feels_avg
    if style.feels_warmer_by:                       # sporda hareketle ısınma payı
        t += sum(style.feels_warmer_by) / len(style.feels_warmer_by)
    if t > 25:
        tmax, bmax, target, outer = 1, 2, 1.0, None
    elif t >= 18:
        tmax, bmax, target, outer = 2, 3, 1.5, None
    elif t >= 10:
        tmax, bmax, target, outer = 3, 3, 2.5, "ceket"
    elif t >= 0:
        tmax, bmax, target, outer = 5, 3, 3.0, "mont"
    else:
        tmax, bmax, target, outer = 5, 3, 3.5, "mont"
    optional = False
    if outer is None and t < 22 and (w.rain_expected or w.windy):
        outer, optional = "ceket", True             # yağmurluk/rüzgarlık: isteğe bağlı katman
    return Needs(temp=t, feels=w.feels_avg, top_max_warmth=tmax, bottom_max_warmth=bmax,
                 top_target=target, outer=outer, outer_optional=optional, warm_accessory=t < 5,
                 rain=w.rain_expected, windy=w.windy, sun=w.high_uv, layer=w.needs_removable_layer,
                 transit=bool(transit and style.transit_tips and w.feels_avg < TRANSIT_BELOW),
                 rain_when=w.rain_window_text)


# ---------------------------------------------------------------- parça havuzu
def _banned(i: Item, style: Style) -> bool:
    """Tarza hiç yakışmayan parça (resmide spor parça, sporda resmi parça)."""
    lo, hi = style.formality
    if lo >= 2 and "spor" in i.styles:
        return True
    if hi <= 1 and i.formality >= 3:
        return True
    return False


def _pool(items: list[Item], cat: str, key: str, style: Style) -> tuple[list[Item], int]:
    """(parçalar, seviye). 0: tarza etiketli, 1: resmiyeti yakın, 2: en yakın alternatif, 3: hiç yok."""
    lo, hi = style.formality
    cat_items = [i for i in items if i.category == cat]
    strict = [i for i in cat_items if key in i.styles]
    if strict:
        return strict, 0
    hi_r = hi if hi <= 1 else hi + 1
    relaxed = [i for i in cat_items if not _banned(i, style) and lo - 1 <= i.formality <= hi_r]
    if relaxed:
        return relaxed, 1
    mid = (lo + hi) / 2
    fallback = sorted((i for i in cat_items if not _banned(i, style)),
                      key=lambda i: abs(i.formality - mid))[:3]
    return (fallback, 2) if fallback else ([], 3)


def _level_warning(style: Style, label: str, level: int) -> str:
    if level == 1:
        return f"{style.name} için {label.lower()} etiketli parçan yok; resmiyeti yakın olanı seçtim."
    return f"{style.name} için uygun {label.lower()} yok; elindeki en yakın alternatifi seçtim."


def _slot(items, cat, key, style, max_warmth, warnings, tiers, count) -> list[Item]:
    label = CATEGORY_LABELS[cat]
    pool, level = _pool(items, cat, key, style)
    if level == 3:
        warnings.append(f"{label} parçan yok; kombin {label.lower()} olmadan kaldı.")
        return []
    if level:
        warnings.append(_level_warning(style, label, level))
    ok = [i for i in pool if max_warmth is None or i.warmth <= max_warmth]
    if not ok:
        ok = sorted(pool, key=lambda i: i.warmth)[:3]
        warnings.append(f"{label}: hava için elindeki en hafif parçayı seçtim, "
                        f"daha hafif bir seçenek eklemen iyi olur.")
    for i in ok:
        tiers[i.id] = level
    if count > 1 and level == 0 and len(ok) < 2 and cat in ("ust", "alt"):
        warnings.append(f"{label} seçeneğin az ({len(ok)}), kombinler birbirine benzeyebilir.")
    return ok


def _outer(items, needs: Needs, key, style, warnings, tiers) -> list[Item | None]:
    if not needs.outer:
        return [None]
    primary = needs.outer
    other = "ceket" if primary == "mont" else "mont"
    pool, level = _pool(items, primary, key, style)
    switched = False
    if level == 3:                                  # asıl kategori yok: yakın kategoriye bak
        pool, level = _pool(items, other, key, style)
        switched = True
        if primary == "mont":
            pool = [i for i in pool if i.warmth >= 4]
        elif needs.temp >= 14:
            pool = []
    elif level and not needs.outer_optional:
        warnings.append(_level_warning(style, CATEGORY_LABELS[primary], level))
    for i in pool:
        tiers[i.id] = level

    spare: list[Item] = []
    if switched and primary == "mont":
        # Hava soğuksa tarza tam uymasa da eldeki montu kullan.
        # Gerçek mont varsa ince ceketler aday listesinden çıkarılır.
        spare = [i for i in items if i.category == "mont"]
        for i in spare:
            tiers[i.id] = 2
        if spare:
            pool = list(spare)

    if not pool:
        if needs.outer_optional:
            if needs.rain:
                warnings.append(f"Yağmur bekleniyor{_when(needs)} ama yağmurluk/rüzgarlık yok; "
                                f"şemsiye almayı unutma.")
            elif needs.windy:
                warnings.append("Rüzgarlı ama rüzgarlığın yok; ince bir rüzgarlık eklemen iyi olur.")
        else:
            warnings.append(f"Hava {needs.feels:.0f}°C ama {POSSESSIVE[primary]} yok, "
                            f"{primary} eklemeni öneririm.")
        return [None]
    if spare:
        warnings.append(f"Montun {style.name.lower()} tarzına tam uymuyor ama hava soğuk, onunla idare ettim; "
                        f"tarza uygun bir mont/palto eklersen iyi olur.")
    elif switched:
        warnings.append(f"{CATEGORY_LABELS[primary]} yok; {other} ile idare ettim.")
    return pool + ([None] if needs.outer_optional else [])


def _accessory(items, needs: Needs, style: Style, warnings) -> list[Item | None]:
    if not needs.warm_accessory or style.formality[0] >= 3:
        return [None]
    cands = [i for i in items if i.category == "aksesuar" and any(w in i.type for w in WARM_ACCESSORIES)]
    if cands:
        return [cands[0]]
    warnings.append("Hava çok soğuk ama bere/atkı/eldivenin yok, eklemeni öneririm.")
    return [None]


# ---------------------------------------------------------------- puanlama
def _is_neutral(color: str) -> bool:
    return any(w in color for w in NEUTRAL_WORDS)


def _tone(color: str) -> str | None:
    if any(w in color for w in WARM_WORDS):
        return "warm"
    if any(w in color for w in COOL_WORDS):
        return "cool"
    return None


def _score(items: list[Item], tiers: dict, needs: Needs, key: str,
           counts: dict, avoid_ids: set) -> float:
    s = 0.0
    top = next((i for i in items if i.category == "ust"), None)
    bottom = next((i for i in items if i.category == "alt"), None)
    shoes = next((i for i in items if i.category == "ayakkabi"), None)
    outer = next((i for i in items if i.category in ("ceket", "mont")), None)
    clothes = [i for i in items if i.category != "aksesuar"]

    for i in items:
        s -= 1.5 * tiers.get(i.id, 0)                # etiketsiz/uzak alternatif cezası
        s += 0.5 if key in i.styles else 0
        s -= 1.5 * counts.get(i.id, 0)               # son günlerde giyilen
        s -= 2.0 * (i.id in avoid_ids)               # bugünkü diğer kombinde kullanılan
    if top:
        s -= abs(top.warmth - needs.top_target)
    s -= 3 * max(0, sum(1 for i in clothes if not _is_neutral(i.color)) - 1)      # en fazla 1 vurgu rengi
    s -= 4 * max(0, sum(1 for i in clothes if i.pattern in PATTERNED) - 1)        # en fazla 1 desenli
    if len({t for t in (_tone(i.color) for i in clothes) if t}) == 2:             # sıcak + soğuk karışımı
        s -= 2
    if top and bottom:
        fits = (top.fit, bottom.fit)
        if fits in (("oversize", "slim"), ("slim", "oversize")):
            s += 2
        elif fits == ("oversize", "oversize"):
            s -= 1.5
        if top.color == bottom.color:
            s += 0.5                                  # ton-sur-ton
    if needs.rain:
        s += 3 * bool(outer and outer.waterproof) + 2 * bool(shoes and shoes.waterproof)
    if needs.outer_optional and outer and (needs.rain or needs.windy):
        s += 1.5
    if outer and needs.outer == "ceket" and outer.warmth >= 5:
        s -= 3                                        # 10-18°C'de kışlık mont fazla
    if outer and needs.outer == "mont" and outer.category == "mont":
        s += 3                                        # soğukta gerçek mont tercih edilir
    if needs.transit and top and top.warmth >= 4:
        s -= 1                                        # toplu taşımada kalın üst terletir
    return s

def _jitter(seed: str, key: str, items) -> float:
    """Günün tohumuna bağlı küçük, deterministik puan oynaması (her gün farklı kombin için)."""
    raw = f"{seed}|{key}|" + ",".join(sorted(i.id for i in items))
    return int(hashlib.md5(raw.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF * 2.0


def _diverse(pool: list[Combo], n: int, penalty: float, already=()) -> list[Combo]:
    """En yüksek puanlıları seçer; aynı üst/alt parçayı tekrar kullanana ceza verir.
    already: daha önce seçilmiş kombinler (bunlarla da çeşitlilik aranır)."""
    rest, chosen, base = list(pool), [], list(already)
    while rest and len(chosen) < n:
        best = max(rest, key=lambda c: c.score - penalty * sum(len(c.core & ch.core) for ch in base + chosen))
        chosen.append(best)
        rest.remove(best)
    return chosen


# ---------------------------------------------------------------- metin
def _name(i: Item) -> str:
    return f"{i.color} {i.type}"


def _fallback_explanation(style: Style, items: list[Item], w: WeatherSummary, needs: Needs) -> str:
    core = ", ".join(_name(i) for i in items if i.category in ("ust", "alt"))
    extra = ""
    if needs.rain:
        extra = " Yağmur ihtimali olduğu için dış katmanı buna göre seçtim."
    elif needs.windy:
        extra = " Rüzgar olduğu için dış katman işe yarar."
    return (f"{core} ile {style.name.lower()} bir kombin kurdum. "
            f"Hava hissedilen {w.feels_avg:.0f}°C, parçalar buna uygun.{extra}")


def _fallback_tips(key: str, items: list[Item], w: WeatherSummary, needs: Needs, style: Style) -> list[str]:
    tips = []
    has_outer = any(i.category in ("ceket", "mont") for i in items)
    has_beanie = any(i.category == "aksesuar" for i in items)
    if needs.transit:
        if has_outer:
            tips.append("Toplu taşımada içerisi sıcak olur: binmeden fermuarı aç, "
                        "binince dış katmanı çıkarıp kolunda taşı, inince tekrar giy.")
        elif has_beanie:
            tips.append("Toplu taşımada içerisi sıcak olur: binince bereni çıkar, inince tekrar tak.")
        else:
            tips.append("Toplu taşımada içerisi sıcak olur: durakta beklerken üstüne giydiğin katmanı "
                        "binince çıkar.")
    if style.feels_warmer_by and has_outer:
        tips.append("Isınınca dış katmanı çıkarıp belinde taşıyabilirsin.")
    elif key in STYLE_TIPS:
        tips.append(STYLE_TIPS[key])
    if w.rain_expected:
        if needs.rain_when:
            tips.append(f"{needs.rain_when} arası yağmur bekleniyor, yanına şemsiye al.")
        else:
            tips.append("Yağmur bekleniyor, yanına şemsiye al.")
    elif w.high_uv:
        tips.append("UV yüksek, güneş gözlüğü ve şapka iyi olur.")
    elif w.windy:
        tips.append("Rüzgarlı, ince katmanı dışta tutmak seni korur.")
    return tips[:2]


def render_text(o: Outfit, items: list[Item]) -> str:
    """Çıktıyı düz metne çevirir (Telegram mesajı için bu temel alınacak)."""
    by_id = {i.id: i for i in items}
    lines = [f"{o.style_name} kombin - {o.city}", o.weather_text, ""]
    for iid in o.item_ids:
        i = by_id.get(iid)
        if i:
            lines.append(f"- {CATEGORY_LABELS[i.category]}: {_name(i)}")
    lines += ["", o.explanation]
    lines += [f"Püf noktası: {t}" for t in o.tips]
    lines += [f"Uyarı: {w}" for w in o.warnings]
    return "\n".join(lines)


# ---------------------------------------------------------------- Gemini
def _gemini_pick(client, style: Style, w: WeatherSummary, needs: Needs, shortlist: list[Combo],
                 count: int, warnings: list[str]) -> list[tuple[Combo, str, list[str]]]:
    lines = []
    for n, c in enumerate(shortlist, 1):
        desc = "; ".join(f"{CATEGORY_LABELS[i.category]}: {i.id} ({_name(i)}, {i.fit})" for i in c.items)
        lines.append(f"K{n}: {desc}")
    rules = "\n".join(f"- {r}" for r in style.rules)
    transit_note = ("Kullanıcı toplu taşıma kullanıyor ve soğukta kalın giyinince içeride terliyor; "
                    "tips içinden biri buna yönelik olsun (binmeden fermuarı açma, binince dış katmanı "
                    "veya bereyi çıkarma, altta ince katman giyme gibi)." if needs.transit else "")
    rain_note = ""
    if needs.rain:
        when = f"{needs.rain_when} arası " if needs.rain_when else ""
        rain_note = (f"Yağmur {when}bekleniyor; mümkünse tips içinden biri bu saatlere "
                     f"ve şemsiyeye değinsin.")
    prompt = f"""Sen samimi, kısa konuşan bir erkek stilistisin. Türkçe yaz.
Tarz: {style.name} - {style.description}
Tarz kuralları:
{rules}
Hava: {w.text()}
Not: etkin sıcaklık {needs.temp:.0f}°C. {'Rüzgarlı. ' if needs.windy else ''}{'UV yüksek. ' if needs.sun else ''}{'Gün içi fark büyük, çıkarılabilir katman iyi olur. ' if needs.layer else ''}
{rain_note}
{transit_note}
Mevcut uyarılar: {'; '.join(warnings) or 'yok'}

Aşağıdaki aday kombinlerden {count} tanesini seç. Seçtiğin kombinler birbirinden farklı olsun (mümkünse farklı üst ve alt).
ÇOK ÖNEMLİ: Yalnızca aday satırlarındaki ID'leri kullan; bir adayın ID'lerini birebir aynen yaz, parça ekleme, çıkarma veya uydurma yapma.
Her kombin için: item_ids (seçilen adayın tüm ID'leri), explanation (2-3 cümle: renk/silüet uyumu ve havaya uygunluk), tips (1-2 adet).
Yazım kuralları:
- Açıklamada yalnızca kombindeki parçaları an, parça türünü ve rengini aday satırlarındaki gibi yaz.
- Püf noktası bu tarza özel pratik bir ipucu olsun (katman çıkarma zamanı, ayakkabı-kemer uyumu, giyiş şekli, renk dengesi gibi). Parçayı övme, "rahat/güzel seçim" gibi genel cümle yazma.
- Birden fazla kombin seçtiysen açıklamalar ve püf noktaları birbirinden farklı olsun.

Adaylar:
""" + "\n".join(lines)
    pick = client.generate([prompt], schema=GeminiPick)
    by_ids = {c.ids: c for c in shortlist}
    out, seen = [], set()
    for o in pick.outfits:
        ids = frozenset(o.item_ids)
        if ids in by_ids and ids not in seen:                    # ID doğrulama
            seen.add(ids)
            out.append((by_ids[ids], o.explanation.strip(), [t.strip() for t in o.tips][:2]))
    if len(out) < count:
        print(f"  Gemini {count} kombin yerine {len(out)} geçerli kombin döndürdü; "
              f"kalanı kural motoru tamamlayacak.")
    return out[:count]


# ---------------------------------------------------------------- önbellek
def _wardrobe_hash(items: list[Item]) -> str:
    raw = "|".join(f"{i.id}:{i.formality}:{i.warmth}:{','.join(sorted(i.styles))}:{i.color}:{i.fit}:{i.waterproof}"
                   for i in sorted(items, key=lambda x: x.id))
    return hashlib.md5(raw.encode()).hexdigest()


def _cache_key(items, style_key, count, w, exclude, avoid_ids, today, transit=False) -> str:
    raw = json.dumps([today.isoformat(), style_key, count, round(w.feels_avg), w.rain_expected,
                      w.windy, w.high_uv, w.rain_window_text, _wardrobe_hash(items),
                      sorted(sorted(e) for e in exclude), sorted(avoid_ids), transit], ensure_ascii=False)
    return hashlib.md5(raw.encode()).hexdigest()


def _cache_load(today: date) -> dict:
    try:
        data = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}
    return {k: v for k, v in data.items() if v.get("date") == today.isoformat()}


def _cache_save(cache: dict) -> None:
    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    CACHE_FILE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")


# ---------------------------------------------------------------- ana fonksiyonlar
def generate_outfits(items: list[Item], style_key: str, styles: dict[str, Style], w: WeatherSummary,
                     count: int = 1, client=None, history: History | None = None,
                     exclude=(), avoid_ids=(), today: date | None = None,
                     history_days: int = 7, use_cache: bool = True,
                     transit: bool = False, variety_seed: str | None = None) -> list[Outfit]:
    """Bir tarz için `count` farklı kombin üretir.
    exclude: tekrar önerilmeyecek kombinler (örn. /alternatif için önceki kombin; ID listeleri)
    avoid_ids: bugünkü başka kombinlerde kullanılan parçalar (hafif ceza)
    transit: soğukta toplu taşıma ipucu eklensin mi (settings.yaml > public_transport;
             tarzın transit_tips ayarı false ise yine eklenmez)."""
    today = today or date.today()
    style = styles[style_key]
    needs = compute_needs(w, style, transit)
    exclude = [frozenset(e) for e in exclude]
    avoid_ids = set(avoid_ids)

    cache_key = None
    if client and use_cache:
        cache_key = _cache_key(items, style_key, count, w, exclude, avoid_ids, today, needs.transit)
        hit = _cache_load(today).get(cache_key)
        if hit:
            return [Outfit(**o) for o in hit["outfits"]]

    warnings: list[str] = []
    tiers: dict[str, int] = {}
    tops = _slot(items, "ust", style_key, style, needs.top_max_warmth, warnings, tiers, count)
    bottoms = _slot(items, "alt", style_key, style, needs.bottom_max_warmth, warnings, tiers, count)
    shoes = _slot(items, "ayakkabi", style_key, style, None, warnings, tiers, count)
    outers = _outer(items, needs, style_key, style, warnings, tiers)
    accs = _accessory(items, needs, style, warnings)

    counts = history.recent_counts(history_days, today) if history else {}
    scored = []
    for combo in itertools.product(tops or [None], bottoms or [None], shoes or [None], outers, accs):
        chosen = [x for x in combo if x]
        if chosen:
            score = _score(chosen, tiers, needs, style_key, counts, avoid_ids)
            if variety_seed:
                score += _jitter(variety_seed, style_key, chosen)
            scored.append(Combo(chosen, score))
    scored.sort(key=lambda c: -c.score)

    if not scored:
        return [Outfit(style=style_key, style_name=style.name, city=w.city, weather_text=w.text(),
                       item_ids=[], explanation="Bu tarz için gardırobunda kullanılabilir parça bulamadım.",
                       warnings=warnings)]

    # son 7 gün tekrar kuralı + alternatif için hariç tutma
    banned_hist = history.recent_sets(history_days, today) if history else set()
    pool = [c for c in scored if c.ids not in banned_hist and c.ids not in exclude]
    if len(pool) < count and banned_hist:
        looser = [c for c in scored if c.ids not in exclude]
        if len(looser) > len(pool):
            warnings.append(f"Son {history_days} günde giymediğin yeterli kombin çıkmadı, tekrar kuralını gevşettim.")
            pool = looser
    if not pool:
        warnings.append("Bu hava ve tarz için başka kombin çıkaramadım, mevcut en iyisini gösteriyorum.")
        pool = scored
    count = min(count, len(pool))

    picks: list[tuple[Combo, str, list[str], str]] = []     # (kombin, açıklama, püf, kaynak)
    if client:
        try:
            shortlist = _diverse(pool, SHORTLIST_SIZE, 1.0)
            for c, expl, tips in _gemini_pick(client, style, w, needs, shortlist, count, warnings):
                picks.append((c, expl, tips, "gemini"))
        except Exception as e:                                # kota, ağ, geçersiz JSON...
            print(f"  Gemini kullanılamadı, yedek motor devrede: {e}")
    if len(picks) < count:
        taken = {p[0].ids for p in picks}
        for c in _diverse([c for c in pool if c.ids not in taken], count - len(picks), 3.0,
                          already=[p[0] for p in picks]):
            picks.append((c, "", [], "rules"))

    outfits = []
    for c, expl, tips, source in picks:
        local = list(warnings)
        shoe = next((i for i in c.items if i.category == "ayakkabi"), None)
        if needs.rain and shoe and not shoe.waterproof:
            local.append(f"Yağmur var{_when(needs)} ama su geçirmez ayakkabın yok; su birikintilerine dikkat.")
        outer_item = next((i for i in c.items if i.category in ("ceket", "mont")), None)
        if needs.outer_optional and not outer_item and not any("rüzgarlık" in m for m in local):
            local.append("Rüzgar/yağmur var; ince bir rüzgarlık eklemen iyi olur.")
        if needs.outer_optional and outer_item and style_key not in outer_item.styles:
            local.append(f"{style.name} için etiketli dış katmanın yok; "
                         f"{outer_item.color} {outer_item.type} ile idare ettim.")
        outfits.append(Outfit(
            style=style_key, style_name=style.name, city=w.city, weather_text=w.text(),
            item_ids=[i.id for i in c.items],
            explanation=expl or _fallback_explanation(style, c.items, w, needs),
            tips=tips or _fallback_tips(style_key, c.items, w, needs, style),
            warnings=list(dict.fromkeys(local)), source=source))

    if cache_key and outfits and all(o.source == "gemini" for o in outfits):
        cache = _cache_load(today)
        cache[cache_key] = {"date": today.isoformat(), "outfits": [o.model_dump() for o in outfits]}
        _cache_save(cache)
    return outfits


def generate_daily_bundle(items, styles, bundle, w, client=None, history=None,
                          today=None, use_cache=True, transit=False, variety_seed=None) -> list[Outfit]:
    """Sabah paketi (settings.yaml > daily_bundle): her tarz için tek Gemini çağrısı."""
    out, used = [], set()
    for entry in bundle:
        if entry.style not in styles:
            continue
        outs = generate_outfits(items, entry.style, styles, w, count=entry.count, client=client,
                                history=history, avoid_ids=used, today=today, use_cache=use_cache,
                                transit=transit, variety_seed=variety_seed)
        for o in outs:
            used.update(o.item_ids)
        out.extend(outs)
    return out