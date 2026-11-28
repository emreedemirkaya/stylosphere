from __future__ import annotations

import hashlib
import io
import json
import re
import time
import unicodedata
from pathlib import Path

from PIL import Image, ImageOps
from pydantic import BaseModel, Field
from google.genai import types

from stylosphere.config import ROOT
from stylosphere.gemini_client import GeminiClient, QuotaExceeded
from stylosphere.styles import Style

WARDROBE_DIR = ROOT / "wardrobe"
DB_FILE = ROOT / "data" / "wardrobe.json"
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}

# klasör adı -> kategori
CATEGORY_DIRS = {"ustler": "ust", "altlar": "alt", "ceketler": "ceket",
                 "montlar": "mont", "ayakkabilar": "ayakkabi", "aksesuarlar": "aksesuar"}
CATEGORY_LABELS = {"ust": "Üst", "alt": "Alt", "ceket": "Ceket", "mont": "Mont",
                   "ayakkabi": "Ayakkabı", "aksesuar": "Aksesuar"}
PATTERNS = ["duz", "cizgili", "kareli", "desenli", "logolu"]
FITS = ["slim", "regular", "oversize"]
SEASONS = ["ilkbahar", "yaz", "sonbahar", "kis"]


class Tags(BaseModel):
    """Gemini'nin her parça için döndürdüğü etiketler."""
    type: str = Field(description="Parça türü, Türkçe (örn. tişört, gömlek, kot pantolon, sneaker)")
    color: str = Field(description="Ana renk, Türkçe tek-iki kelime (örn. siyah, lacivert, ekru)")
    pattern: str = Field(description="duz, cizgili, kareli, desenli veya logolu")
    fit: str = Field(description="slim, regular veya oversize")
    warmth: int = Field(description="Sıcaklık/kalınlık 1-5")
    waterproof: bool = Field(description="Su geçirmez / su itici mi")
    seasons: list[str] = Field(description="ilkbahar, yaz, sonbahar, kis değerlerinden uygun olanlar")
    formality: int = Field(description="Resmiyet seviyesi 1-5")
    styles: list[str] = Field(description="Uygun tarz anahtarları")
    description: str = Field(description="Tek kısa cümle Türkçe açıklama")

class IndexedTags(Tags):
    index: int = Field(description="Fotoğraf numarası (1'den başlar)")


class BatchTags(BaseModel):
    items: list[IndexedTags]
    
class Item(Tags):
    id: str
    file: str            # proje köküne göre yol
    category: str
    sha: str             # dosya değişti mi anlamak için
    confirmed: bool = False


def slugify(text: str) -> str:
    text = text.replace("ı", "i").replace("İ", "I")
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def normalize_tags(tags: Tags, styles: dict[str, Style]) -> Tags:
    """Gemini çıktısını temizler: aralıkları sınırlar, bilinmeyen tarzları atar."""
    t = tags.model_copy()
    t.type, t.color = t.type.strip().lower(), t.color.strip().lower()
    t.pattern = t.pattern if t.pattern in PATTERNS else "duz"
    t.fit = t.fit if t.fit in FITS else "regular"
    t.warmth = min(5, max(1, int(t.warmth)))
    t.formality = min(5, max(1, int(t.formality)))
    t.seasons = [s for s in t.seasons if s in SEASONS] or list(SEASONS)
    t.styles = [s for s in dict.fromkeys(t.styles) if s in styles]
    if t.formality >= 3:                       # resmi parça spor tarzında olmaz
        t.styles = [s for s in t.styles if s != "spor"]
    if not t.styles:                           # resmiyet aralığına göre doldur
        t.styles = [k for k, s in styles.items()
                    if s.formality[0] <= t.formality <= s.formality[1] and k != "spor"] or ["gunluk"]
    return t


def build_prompt(styles: dict[str, Style]) -> str:
    style_lines = "\n".join(
        f'- "{k}": {s.description} (resmiyet {s.formality[0]}-{s.formality[1]})' for k, s in styles.items())
    return f"""Sen bir erkek giyim uzmanısın. Aşağıda numaralı birkaç fotoğraf var; her fotoğrafta TEK bir kıyafet parçası görünüyor.
Her fotoğraf için tam bir kayıt döndür ve index alanına fotoğraf numarasını yaz.
Kategori ve dosya adı ipucu her fotoğrafın başlığında yazıyor (görüntü ile çelişirse görüntüye güven).

Kurallar:
- type, color, description Türkçe yazılsın.
- pattern: duz, cizgili, kareli, desenli, logolu
- fit: slim, regular, oversize
- warmth: 1 çok ince/nefes alan (şort, ince tişört), 2 ince, 3 orta (sweatshirt, ince ceket), 4 kalın (kazak, kalın ceket), 5 çok kalın (kışlık mont)
- waterproof: kumaş su geçirmez/su itici görünüyorsa true
- seasons: ilkbahar, yaz, sonbahar, kis
- formality: 1 çok rahat/spor, 2 günlük, 3 yarı resmi, 4 resmi, 5 çok resmi (takım elbise, klasik ayakkabı)
- styles: aşağıdaki tarz anahtarlarından uygun olanlar (bir parça birden fazla tarza uygun olabilir):
{style_lines}
- "spor" sadece spor/teknik parçalar içindir (muscle/atlet tişört, eşofman, tayt, spor şort, koşu ayakkabısı gibi).
Yalnızca JSON döndür."""

def image_bytes(path: Path, max_side: int = 1024) -> bytes:
    """Göndermeden önce küçültür (hız ve kota için)."""
    img = ImageOps.exif_transpose(Image.open(path))
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        bg = Image.new("RGB", img.size, (255, 255, 255))
        bg.paste(img, mask=img.getchannel("A"))
        img = bg
    else:
        img = img.convert("RGB")
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=88)
    return buf.getvalue()


def load_db() -> list[Item]:
    if not DB_FILE.exists():
        return []
    return [Item(**d) for d in json.loads(DB_FILE.read_text(encoding="utf-8"))]


def save_db(items: list[Item]) -> None:
    DB_FILE.parent.mkdir(parents=True, exist_ok=True)
    DB_FILE.write_text(json.dumps([i.model_dump() for i in items], ensure_ascii=False, indent=2),
                       encoding="utf-8")


def scan_files() -> list[tuple[str, Path]]:
    out = []
    for folder, cat in CATEGORY_DIRS.items():
        for p in sorted((WARDROBE_DIR / folder).glob("*")):
            if p.suffix.lower() in IMAGE_EXTS:
                out.append((cat, p))
    return out


BATCH_SIZE = 5


def sync_wardrobe(client: GeminiClient, styles: dict[str, Style], force: bool = False,
                  only: str | None = None, delay: float = 4.0,
                  batch_size: int = BATCH_SIZE) -> list[Item]:
    """Yeni/değişen fotoğrafları gruplar halinde etiketler. Her gruptan sonra kaydeder."""
    items = load_db()
    by_file = {i.file: i for i in items}
    files = scan_files()
    present = {str(p.relative_to(ROOT)) for _, p in files}
    items = [i for i in items if i.file in present]          # silinen dosyaları düş
    used_ids = {i.id for i in items}

    todo = []   # (kategori, yol, göreli yol, sha, id, eski kayıt)
    for cat, path in files:
        rel = str(path.relative_to(ROOT))
        sha = hashlib.md5(path.read_bytes()).hexdigest()
        old = by_file.get(rel)
        item_id = old.id if old else slugify(path.stem)
        if only and item_id != only:
            continue
        if old and old.sha == sha and not force:
            continue
        if not old:
            base, n = item_id, 2
            while item_id in used_ids:
                item_id, n = f"{base}_{n}", n + 1
            used_ids.add(item_id)
        todo.append((cat, path, rel, sha, item_id, old))

    print(f"{len(todo)} parça etiketlenecek ({batch_size}lik gruplar halinde).")
    for start in range(0, len(todo), batch_size):
        batch = todo[start:start + batch_size]
        contents = [build_prompt(styles)]
        for n, (cat, path, *_rest) in enumerate(batch, 1):
            contents.append(f"Fotoğraf {n} - kategori: {CATEGORY_LABELS[cat]}, dosya adı: {path.name}")
            contents.append(types.Part.from_bytes(data=image_bytes(path, 768), mime_type="image/jpeg"))
        print("Etiketleniyor: " + ", ".join(b[1].name for b in batch))
        try:
            result = client.generate(contents, schema=BatchTags)
        except QuotaExceeded as e:
            print(f"DURDU: {e}\n(Şimdiye kadarki etiketler kaydedildi, sonra devam edebilirsin.)")
            break
        except Exception as e:
            print(f"  HATA: {e}")
            continue
        got = {t.index: t for t in result.items}
        for n, (cat, path, rel, sha, item_id, old) in enumerate(batch, 1):
            tags = got.get(n)
            if tags is None:
                print(f"  Eksik sonuç: {path.name} (sonraki çalıştırmada tekrar denenecek)")
                continue
            clean = normalize_tags(Tags.model_validate(tags.model_dump(exclude={"index"})), styles)
            new = Item(**clean.model_dump(), id=item_id, file=rel, category=cat, sha=sha,
                       confirmed=bool(old and old.confirmed and old.sha == sha))
            items = [i for i in items if i.id != item_id] + [new]
        save_db(items)
        time.sleep(delay)
    save_db(items)
    return items


def style_report(items: list[Item], styles: dict[str, Style]) -> dict[str, list[str]]:
    """Her tarz için eksik/önerilen parça uyarıları. Boş liste = tarz tamam."""
    report: dict[str, list[str]] = {}
    for key, st in styles.items():
        msgs = []
        for need, label in ((st.requires, "EKSİK"), (st.recommended, "öneri")):
            for cat, n in need.items():
                have = sum(1 for i in items if i.category == cat and key in i.styles)
                if have < n:
                    msgs.append(f"{label}: {CATEGORY_LABELS[cat]} {have}/{n}")
        report[key] = msgs
    return report