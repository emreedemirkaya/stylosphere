"""Gardırop etiketleme aracı.

  python scripts/tag_wardrobe.py tag              # yeni/değişen fotoğrafları etiketle
  python scripts/tag_wardrobe.py tag --force      # hepsini baştan etiketle
  python scripts/tag_wardrobe.py tag --only ID    # tek parçayı yeniden etiketle
  python scripts/tag_wardrobe.py show             # tablo
  python scripts/tag_wardrobe.py set ID alan=değer ...   # düzeltme
  python scripts/tag_wardrobe.py report           # tarz bazında eksikler
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from stylosphere.gemini_client import GeminiClient, calls_today  # noqa: E402
from stylosphere.styles import load_styles  # noqa: E402
from stylosphere.wardrobe import (CATEGORY_LABELS, FITS, PATTERNS, SEASONS, load_db,  # noqa: E402
                                  save_db, style_report, sync_wardrobe)


def cmd_show(items):
    print(f"{'ID':26}{'KAT':10}{'TÜR':18}{'RENK':13}{'DESEN':9}{'KALIP':9}{'SIC':4}{'SU':4}{'RES':4}TARZLAR")
    for i in sorted(items, key=lambda x: (x.category, x.id)):
        print(f"{i.id[:25]:26}{CATEGORY_LABELS[i.category]:10}{i.type[:17]:18}{i.color[:12]:13}"
              f"{i.pattern:9}{i.fit:9}{i.warmth:<4}{'evet' if i.waterproof else '-':4}{i.formality:<4}"
              f"{','.join(i.styles)}{'' if i.confirmed else '  ?'}")
    print(f"\n{len(items)} parça. '?' = senin onaylamadığın otomatik etiket.")


def cmd_set(items, item_id, pairs, styles):
    item = next((i for i in items if i.id == item_id), None)
    if not item:
        sys.exit(f"Parça bulunamadı: {item_id}")
    for pair in pairs:
        key, _, val = pair.partition("=")
        if key in ("type", "color", "description"):
            setattr(item, key, val)
        elif key == "pattern" and val in PATTERNS:
            item.pattern = val
        elif key == "fit" and val in FITS:
            item.fit = val
        elif key in ("warmth", "formality") and val.isdigit() and 1 <= int(val) <= 5:
            setattr(item, key, int(val))
        elif key == "waterproof" and val in ("evet", "hayir", "true", "false"):
            item.waterproof = val in ("evet", "true")
        elif key == "seasons" and all(s in SEASONS for s in val.split(",")):
            item.seasons = val.split(",")
        elif key == "styles" and all(s in styles for s in val.split(",")):
            item.styles = val.split(",")
        else:
            sys.exit(f"Geçersiz düzeltme: {pair}")
    item.confirmed = True
    save_db(items)
    print(f"Güncellendi: {item.id}")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("tag")
    t.add_argument("--force", action="store_true")
    t.add_argument("--only")
    t.add_argument("--delay", type=float, default=4.0)
    sub.add_parser("show")
    s = sub.add_parser("set")
    s.add_argument("id")
    s.add_argument("pairs", nargs="+")
    sub.add_parser("report")
    args = ap.parse_args()

    styles = load_styles()
    if args.cmd == "tag":
        items = sync_wardrobe(GeminiClient(), styles, force=args.force, only=args.only, delay=args.delay)
        print(f"\nBitti. {len(items)} parça kayıtlı. Bugünkü Gemini çağrısı: {calls_today()}")
    elif args.cmd == "show":
        cmd_show(load_db())
    elif args.cmd == "set":
        cmd_set(load_db(), args.id, args.pairs, styles)
    elif args.cmd == "report":
        items = load_db()
        for key, msgs in style_report(items, styles).items():
            print(f"{styles[key].name:14}{'TAMAM' if not msgs else ''}")
            for m in msgs:
                print(f"    - {m}")


if __name__ == "__main__":
    main()