import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PIL import Image, ImageOps  # noqa: E402
from rembg import new_session, remove  # noqa: E402

from stylosphere.config import ROOT  # noqa: E402
from stylosphere.wardrobe import load_db  # noqa: E402

OUT = ROOT / "data" / "cutouts"
MAX_SIDE = 900


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    items = load_db()
    session = new_session()
    done = 0
    for item in items:
        target = OUT / f"{item.id}.png"
        if target.exists() and not args.force:
            continue
        src = ROOT / item.file
        print(f"İşleniyor: {item.id}")
        try:
            img = ImageOps.exif_transpose(Image.open(src)).convert("RGBA")
            img.thumbnail((MAX_SIDE, MAX_SIDE))
            cut = remove(img, session=session)
            bbox = cut.getchannel("A").point(lambda p: 255 if p > 20 else 0).getbbox()
            if bbox:
                cut = cut.crop(bbox)
            cut.save(target)
            done += 1
        except Exception as e:
            print(f"  HATA ({item.id}): {e}")
    print(f"Bitti. {done} yeni kesit üretildi -> {OUT}")


if __name__ == "__main__":
    main()