from __future__ import annotations

from stylosphere.engine import Outfit
from stylosphere.wardrobe import CATEGORY_LABELS, Item
from stylosphere.weather import WeatherSummary

LIMIT = 4000                      # Telegram mesaj sınırı 4096
ORDER = {"mont": 0, "ceket": 0, "ust": 1, "alt": 2, "ayakkabi": 3, "aksesuar": 4}


def format_morning_message(w: WeatherSummary, outfits: list[Outfit], items: list[Item],
                           late_min: int = 0) -> str:
    by_id = {i.id: i for i in items}
    lines = ["Günaydın! ☀️", w.text()]
    if late_min >= 10:
        lines.append(f"(Gönderim {late_min} dk gecikti.)")
    totals: dict[str, int] = {}
    for o in outfits:
        totals[o.style] = totals.get(o.style, 0) + 1
    seen: dict[str, int] = {}
    for o in outfits:
        seen[o.style] = seen.get(o.style, 0) + 1
        title = o.style_name if totals[o.style] == 1 else f"{o.style_name} {seen[o.style]}"
        lines += ["", f"▪ {title}"]
        parts = sorted((by_id[i] for i in o.item_ids if i in by_id), key=lambda i: ORDER[i.category])
        for i in parts:
            lines.append(f"  {CATEGORY_LABELS[i.category]}: {i.color} {i.type}")
        if o.tips:
            lines.append(f"  💡 {o.tips[0]}")
        if o.warnings:
            lines.append(f"  ⚠️ {o.warnings[0]}")
    text = "\n".join(lines)
    return text if len(text) <= LIMIT else text[:LIMIT - 1].rstrip() + "…"