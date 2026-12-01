"""Telegram botunun saf yardımcıları: tarz çözme, saat ayrıştırma, mesaj ve klavye metinleri."""
from __future__ import annotations

import re
from collections import Counter

from stylosphere.engine import Outfit
from stylosphere.styles import Style
from stylosphere.wardrobe import CATEGORY_LABELS, Item, slugify, style_report

CAPTION_LIMIT = 1000        # Telegram fotoğraf açıklaması en fazla 1024 karakter

HELP_TEXT = """Komutlar:
/sabah - sabah paketini şimdi gönder (deneme)
/kombin [tarz] - anlık kombin (örn. /kombin spor)
/alternatif [tarz] - aynı hava için farklı bir kombin
/tarzlar - tarz listesi
/tarz <ad> - varsayılan tarzı değiştir
/sehir <ad> - şehri değiştir (örn. /sehir Çorlu, Tekirdağ)
/saat HH:MM - sabah bildirim saati
/toplutasima [aç|kapat] - soğukta toplu taşıma ipuçları
/gardirop - gardırop özeti ve eksikler
/yardim - bu liste

Kombinin altındaki butonlarla tarzı değiştirebilir, başka kombin isteyebilirsin. Giydiğin kombini "Giydim" ile işaretlersen 7 gün tekrar önermem."""


def _key(text: str) -> str:
    return slugify(text).replace("_", "")


def resolve_style(arg: str, styles: dict[str, Style]) -> str | None:
    """'yarı resmi', 'yari', 'şık', 'SPOR' gibi yazımları tarz anahtarına çevirir; bulamazsa None."""
    q = _key(arg or "")
    if not q:
        return None
    names = {k: {_key(k), _key(s.name)} for k, s in styles.items()}
    for key, ns in names.items():
        if q in ns:
            return key
    hits = [k for k, ns in names.items() if any(n.startswith(q) for n in ns)]
    return hits[0] if len(hits) == 1 else None


def parse_time(text: str) -> str | None:
    m = re.fullmatch(r"\s*(\d{1,2})[:.](\d{2})\s*", text or "")
    if not m:
        return None
    hour, minute = int(m.group(1)), int(m.group(2))
    if hour > 23 or minute > 59:
        return None
    return f"{hour:02d}:{minute:02d}"


def styles_text(styles: dict[str, Style]) -> str:
    return "\n".join(f"• {s.name}: {s.description} (/kombin {k})" for k, s in styles.items())


def format_caption(o: Outfit, items: list[Item], limit: int = CAPTION_LIMIT) -> str:
    by_id = {i.id: i for i in items}
    lines = [f"{o.style_name} kombin", o.weather_text, ""]
    for iid in o.item_ids:
        i = by_id.get(iid)
        if i:
            lines.append(f"• {CATEGORY_LABELS[i.category]}: {i.color} {i.type}")
    if o.explanation:
        lines += ["", o.explanation]
    lines += [f"💡 Püf noktası: {t}" for t in o.tips[:2]]
    lines += [f"⚠️ {w}" for w in o.warnings[:2]]
    text = "\n".join(lines)
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def keyboard_layout(styles: dict[str, Style], current: str | None = None, worn: bool = False,
                    per_row: int = 3) -> list[list[tuple[str, str]]]:
    """[(buton yazısı, callback verisi)] satırları. s:<tarz> = o tarzda yeni kombin, w = giydim."""
    buttons = [(("• " if k == current else "") + s.name.split(" / ")[0], f"s:{k}")
               for k, s in styles.items()]
    rows = [buttons[i:i + per_row] for i in range(0, len(buttons), per_row)]
    last = []
    if current:
        last.append(("Başka kombin", f"s:{current}"))
    if not worn:
        last.append(("Giydim ✅", "w"))
    if last:
        rows.append(last)
    return rows


def wardrobe_text(items: list[Item], styles: dict[str, Style]) -> str:
    cats = Counter(i.category for i in items)
    lines = [f"Gardırop: {len(items)} parça",
             ", ".join(f"{label} {cats.get(c, 0)}" for c, label in CATEGORY_LABELS.items()),
             "", "Tarzlara uygun parça sayısı:"]
    for key, st in styles.items():
        lines.append(f"• {st.name}: {sum(1 for i in items if key in i.styles)}")
    lines += ["", "Eksikler:"]
    missing = [(styles[k].name, m) for k, m in style_report(items, styles).items() if m]
    if missing:
        lines += [f"• {name}: " + "; ".join(msgs) for name, msgs in missing]
    else:
        lines.append("Yok, hepsi tamam.")
    return "\n".join(lines)