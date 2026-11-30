import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from stylosphere.card import (AVATAR_CUT, build_card, ensure_avatar_cutout,  # noqa: E402
                              next_output_path)
from stylosphere.config import load_settings  # noqa: E402
from stylosphere.engine import generate_outfits, render_text  # noqa: E402
from stylosphere.fake_weather import SCENARIOS, scenario  # noqa: E402
from stylosphere.styles import load_styles  # noqa: E402
from stylosphere.wardrobe import load_db  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("style", nargs="?", default="spor")
    ap.add_argument("--scenario", default="bugün", help="sahte hava senaryosu (adının bir parçası yeterli)")
    ap.add_argument("--real", action="store_true", help="gerçek hava durumu kullan")
    ap.add_argument("--gemini", action="store_true", help="Gemini ile açıklama yazdır (kota harcar)")
    ap.add_argument("--count", type=int, default=1)
    ap.add_argument("--avatar-only", action="store_true")
    ap.add_argument("--refresh-avatar", action="store_true")
    ap.add_argument("--avatar-model", default=None)
    args = ap.parse_args()

    avatar = ensure_avatar_cutout(force=args.refresh_avatar, model=args.avatar_model)
    if avatar is None:
        print("UYARI: avatar/avatar.jpg bulunamadı, kart avatarsız üretilecek.")
    else:
        print(f"Avatar kesiti hazır: {AVATAR_CUT}")
    if args.avatar_only:
        return

    items, styles, settings = load_db(), load_styles(), load_settings()
    if args.style not in styles:
        sys.exit(f"Bilinmeyen tarz: {args.style}. Seçenekler: {', '.join(styles)}")
    if args.real:
        from stylosphere.weather import get_weather
        w = asyncio.run(get_weather(settings.city, settings.region, settings.country_code,
                                    settings.timezone, settings.latitude, settings.longitude))
    else:
        name = next((k for k in SCENARIOS if args.scenario in k), None)
        if name is None:
            sys.exit(f"Senaryo bulunamadı. Seçenekler: {', '.join(SCENARIOS)}")
        w = scenario(name)
    client = None
    if args.gemini:
        from stylosphere.gemini_client import GeminiClient
        client = GeminiClient()

    outs = generate_outfits(items, args.style, styles, w, count=args.count, client=client,
                            transit=settings.public_transport, use_cache=args.gemini)
    for o in outs:
        path = build_card(o, items, next_output_path(args.style), avatar)
        print("-" * 60)
        print(render_text(o, items))
        print(f"\nKart: {path}")


if __name__ == "__main__":
    main()