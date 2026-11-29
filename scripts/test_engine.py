import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from stylosphere.config import load_settings  # noqa: E402
from stylosphere.engine import generate_daily_bundle, generate_outfits, render_text  # noqa: E402
from stylosphere.fake_weather import SCENARIOS, scenario  # noqa: E402
from stylosphere.history import History  # noqa: E402
from stylosphere.styles import load_styles  # noqa: E402
from stylosphere.wardrobe import load_db  # noqa: E402

MATRIX_STYLES = ["gunluk", "spor", "yari_resmi", "resmi", "sik_davet"]


def matrix(items, styles):
    all_warnings: dict[str, set] = {k: set() for k in MATRIX_STYLES}
    for name in SCENARIOS:
        w = scenario(name)
        print(f"\n=== {name.upper()}  |  {w.text()}")
        for key in MATRIX_STYLES:
            if key not in styles:
                continue
            o = generate_outfits(items, key, styles, w, count=1, client=None, use_cache=False)[0]
            print(f"  {key:11} {' + '.join(o.item_ids) or '(kombin kurulamadı)'}   [uyarı: {len(o.warnings)}]")
            all_warnings[key].update(o.warnings)
    print("\n=== UYARILAR (tarz bazında, tüm senaryolar)")
    for key, ws in all_warnings.items():
        print(f"\n{styles[key].name}:")
        for m in sorted(ws) or ["(uyarı yok)"]:
            print(f"  - {m}")


def real_run(items, styles, settings):
    from stylosphere.gemini_client import GeminiClient
    from stylosphere.weather import get_weather
    w = asyncio.run(get_weather(settings.city, settings.region, settings.country_code,
                                settings.timezone, settings.latitude, settings.longitude))
    print(w.text(), "\n")
    outs = generate_daily_bundle(items, styles, settings.daily_bundle, w, client=GeminiClient(),
                                 history=History(path=None), transit=settings.public_transport)
    for o in outs:
        print("-" * 60)
        print(render_text(o, items))
        print(f"[kaynak: {o.source}]")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--gemini", action="store_true")
    args = ap.parse_args()
    items, styles, settings = load_db(), load_styles(), load_settings()
    real_run(items, styles, settings) if args.gemini else matrix(items, styles)