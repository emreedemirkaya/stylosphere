"""wardrobe/ altındaki fotoğrafları hazırlar.

- HEIC/HEIF -> JPG
- Telefonun yön bilgisini (EXIF) uygular
- Düz arka planda parça çok küçükse parçanın etrafını kırpar
- 2000 px'den büyükleri küçültür
- 800 px'den küçükleri uyarır
Değiştirilen dosyaların orijinali data/originals/ altına yedeklenir.
Kullanım (proje kökünden):  python scripts/prepare_photos.py
"""
import shutil
from pathlib import Path

from PIL import Image, ImageChops, ImageOps
from pillow_heif import register_heif_opener

register_heif_opener()

ROOT = Path(__file__).resolve().parents[1]
WARDROBE = ROOT / "wardrobe"
BACKUP = ROOT / "data" / "originals"
EXTS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}
MAX_SIDE = 2000
MIN_LONG_SIDE = 350
CROP_IF_BELOW = 0.45   # parça kadrajın bu oranından azını kaplıyorsa kırp
MARGIN = 0.08          # kırpmada parçanın etrafında bırakılacak pay


def backup(path: Path) -> None:
    dest = BACKUP / path.relative_to(ROOT)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, dest)


def object_bbox(img: Image.Image):
    """Parçanın sınırlarını bulur. Şeffaf PNG'de alfa kanalını, düz arka planda
    köşe rengine göre farkı kullanır. Arka plan düz değilse None döner."""
    if img.mode in ("RGBA", "LA"):
        return img.getchannel("A").point(lambda p: 255 if p > 10 else 0).getbbox()
    rgb = img.convert("RGB")
    w, h = rgb.size
    corners = [rgb.getpixel(c) for c in [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)]]
    if any(max(abs(a - b) for a, b in zip(corners[0], c)) > 25 for c in corners[1:]):
        return None  # köşeler farklı renk: düz arka plan değil, dokunma
    diff = ImageChops.difference(rgb, Image.new("RGB", rgb.size, corners[0])).convert("L")
    return diff.point(lambda p: 255 if p > 30 else 0).getbbox()


def autocrop(img: Image.Image):
    bbox = object_bbox(img)
    if not bbox:
        return img, False
    w, h = img.size
    bw, bh = bbox[2] - bbox[0], bbox[3] - bbox[1]
    if bw * bh >= CROP_IF_BELOW * w * h:
        return img, False
    m = int(MARGIN * max(bw, bh))
    box = (max(0, bbox[0] - m), max(0, bbox[1] - m), min(w, bbox[2] + m), min(h, bbox[3] + m))
    return img.crop(box), True


def process(path: Path) -> None:
    img = Image.open(path)
    img.load()
    orig_size = img.size
    orient = img.getexif().get(274, 1)          # EXIF yön etiketi
    img = ImageOps.exif_transpose(img)
    notes = []

    is_heic = path.suffix.lower() in {".heic", ".heif"}
    rotated = orient != 1
    img, cropped = autocrop(img)
    too_big = max(img.size) > MAX_SIDE

    if max(img.size) < MIN_LONG_SIDE:
        print(f"  UYARI: {path.name} çok küçük ({img.size[0]}x{img.size[1]}), "
              f"uzun kenar en az {MIN_LONG_SIDE}px olmalı")

    if not (is_heic or too_big or rotated or cropped):
        return

    backup(path)
    if cropped:
        notes.append("kırpıldı")
    if too_big:
        img.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
        notes.append("küçültüldü")
    if rotated:
        notes.append("yön düzeltildi")
    if is_heic:
        target = path.with_suffix(".jpg")
        img.convert("RGB").save(target, quality=92)
        path.unlink()
        notes.append("HEIC -> JPG")
    else:
        ext = path.suffix.lower()
        if ext in {".jpg", ".jpeg"}:
            img.convert("RGB").save(path, quality=92)
        elif ext == ".webp":
            img.save(path, quality=92)
        else:
            img.save(path)
    print(f"  {path.name}: {', '.join(notes)} ({orig_size[0]}x{orig_size[1]} -> {img.size[0]}x{img.size[1]})")


def main() -> None:
    files = [p for p in sorted(WARDROBE.rglob("*")) if p.is_file() and p.suffix.lower() in EXTS]
    print(f"{len(files)} fotoğraf bulundu.")
    for p in files:
        try:
            process(p)
        except Exception as e:  # bozuk dosya diğerlerini durdurmasın
            print(f"  HATA: {p.name}: {e}")
    print("Bitti.")


if __name__ == "__main__":
    main()