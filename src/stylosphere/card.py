from __future__ import annotations

import math
from datetime import date
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

from stylosphere.config import ROOT
from stylosphere.engine import Outfit
from stylosphere.wardrobe import CATEGORY_LABELS, Item

CUTOUT_DIR = ROOT / "data" / "cutouts"
AVATAR_CUT = ROOT / "data" / "avatar_cutout.png"
OUTPUT_DIR = ROOT / "outputs"

W, H = 1080, 1350
BG = (244, 241, 236)
PANEL = (255, 255, 255)
FOOTER_BG = (232, 226, 216)
INK = (34, 34, 38)
MUTED = (112, 112, 120)
ORDER = {"mont": 0, "ceket": 0, "ust": 1, "alt": 2, "ayakkabi": 3, "aksesuar": 4}

FONT_REGULAR = ["/System/Library/Fonts/Supplemental/Arial.ttf", "/Library/Fonts/Arial.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "C:\\Windows\\Fonts\\arial.ttf"]
FONT_BOLD = ["/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/Library/Fonts/Arial Bold.ttf",
             "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "C:\\Windows\\Fonts\\arialbd.ttf"]


# ---------------------------------------------------------------- yardımcılar
def _font(paths: list[str], size: int):
    for p in paths:
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size)
    except TypeError:
        return ImageFont.load_default()


def _ellipsize(d: ImageDraw.ImageDraw, text: str, font, max_w: float) -> str:
    if d.textlength(text, font=font) <= max_w:
        return text
    while text and d.textlength(text + "…", font=font) > max_w:
        text = text[:-1]
    return text + "…"


def _wrap(d: ImageDraw.ImageDraw, text: str, font, max_w: float, max_lines: int) -> list[str]:
    lines, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if d.textlength(trial, font=font) <= max_w:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = _ellipsize(d, lines[-1].rstrip(".,;") + "…", font, max_w)
    return lines


def _fit(img: Image.Image, box_w: float, box_h: float, max_scale: float = 1.5) -> Image.Image:
    s = min(box_w / img.width, box_h / img.height, max_scale)
    return img.resize((max(1, int(img.width * s)), max(1, int(img.height * s))), Image.LANCZOS)


def _paste_with_shadow(canvas: Image.Image, img: Image.Image, x: int, y: int) -> None:
    pad = 18
    alpha = img.getchannel("A").point(lambda p: int(p * 0.28))
    black = Image.new("RGBA", img.size, (0, 0, 0, 255))
    black.putalpha(alpha)
    shadow = Image.new("RGBA", (img.width + 2 * pad, img.height + 2 * pad), (0, 0, 0, 0))
    shadow.paste(black, (pad, pad + 6), black)
    shadow = shadow.filter(ImageFilter.GaussianBlur(8))
    canvas.paste(shadow, (x - pad, y - pad), shadow)
    canvas.paste(img, (x, y), img)


# ---------------------------------------------------------------- kıyafet ve avatar görselleri
def _remove_white_bg(img: Image.Image, thresh: int = 28) -> Image.Image:
    """Köşelerden başlayarak düz arka planı şeffaf yapar (kesit dosyası yoksa yedek yöntem)."""
    rgb = img.convert("RGB")
    w, h = rgb.size
    marker = (255, 0, 255)
    marked = rgb.copy()
    for xy in [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)]:
        ImageDraw.floodfill(marked, xy, marker, thresh=thresh)
    diff = ImageChops.difference(marked, Image.new("RGB", (w, h), marker)).convert("L")
    mask = diff.point(lambda p: 0 if p < 3 else 255)
    out = rgb.convert("RGBA")
    out.putalpha(mask)
    bbox = mask.getbbox()
    return out.crop(bbox) if bbox else out


def load_item_image(item: Item, cutout_dir: Path = CUTOUT_DIR) -> Image.Image:
    p = cutout_dir / f"{item.id}.png"
    if p.exists():
        return Image.open(p).convert("RGBA")
    src = ROOT / item.file
    return _remove_white_bg(ImageOps.exif_transpose(Image.open(src)))


def find_avatar() -> Path | None:
    for ext in ("jpg", "jpeg", "png", "webp"):
        p = ROOT / "avatar" / f"avatar.{ext}"
        if p.exists():
            return p
    return None


def ensure_avatar_cutout(force: bool = False, model: str | None = None) -> Image.Image | None:
    """Avatarın arka planını rembg ile siler; sonuç önbelleğe alınır, fotoğraf değişince yenilenir."""
    src = find_avatar()
    if src is None:
        return None
    if AVATAR_CUT.exists() and not force and AVATAR_CUT.stat().st_mtime >= src.stat().st_mtime:
        return Image.open(AVATAR_CUT).convert("RGBA")
    from rembg import new_session, remove          # ağır içe aktarma: sadece gerektiğinde
    img = ImageOps.exif_transpose(Image.open(src)).convert("RGBA")
    img.thumbnail((1600, 1600))
    session = new_session(model) if model else new_session()
    cut = remove(img, session=session)
    bbox = cut.getchannel("A").point(lambda p: 255 if p > 20 else 0).getbbox()
    if bbox:
        cut = cut.crop(bbox)
    AVATAR_CUT.parent.mkdir(parents=True, exist_ok=True)
    cut.save(AVATAR_CUT)
    return cut


# ---------------------------------------------------------------- kart
def next_output_path(style_key: str, day: date | None = None, out_dir: Path = OUTPUT_DIR) -> Path:
    day = day or date.today()
    n = 1
    while (out_dir / f"{day.isoformat()}_{style_key}_{n}.png").exists():
        n += 1
    return out_dir / f"{day.isoformat()}_{style_key}_{n}.png"


def build_card(outfit: Outfit, items: list[Item], out_path: Path, avatar: Image.Image | None = None,
               cutout_dir: Path = CUTOUT_DIR) -> Path:
    by_id = {i.id: i for i in items}
    chosen = sorted((by_id[i] for i in outfit.item_ids if i in by_id), key=lambda i: ORDER[i.category])

    canvas = Image.new("RGBA", (W, H), BG + (255,))
    d = ImageDraw.Draw(canvas)
    f_title, f_sub = _font(FONT_BOLD, 56), _font(FONT_REGULAR, 26)
    f_cat, f_name = _font(FONT_REGULAR, 19), _font(FONT_BOLD, 23)
    f_foot, f_big = _font(FONT_REGULAR, 24), _font(FONT_BOLD, 24)

    # başlık ve hava özeti
    d.text((60, 44), f"{outfit.style_name} kombin", font=f_title, fill=INK)
    y = 118
    for line in _wrap(d, outfit.weather_text, f_sub, W - 120, 2):
        d.text((60, y), line, font=f_sub, fill=MUTED)
        y += 34

    # alt bilgi: ilk uyarı, yoksa ilk püf noktası
    foot_lines: list[str] = []
    if outfit.warnings:
        foot_lines = _wrap(d, "Uyarı: " + outfit.warnings[0], f_foot, W - 120, 3)
    elif outfit.tips:
        foot_lines = _wrap(d, "Püf noktası: " + outfit.tips[0], f_foot, W - 120, 3)
    foot_h = 36 + 32 * len(foot_lines) if foot_lines else 0

    top, bottom = 205, H - 40 - (foot_h + 20 if foot_h else 0)
    ph = bottom - top
    av_x, av_w = 40, 440
    it_x, it_w = 500, 540

    # avatar paneli
    d.rounded_rectangle((av_x, top, av_x + av_w, bottom), radius=28, fill=PANEL)
    if avatar is not None:
        a = _fit(avatar, av_w - 48, ph - 48, max_scale=1.0)
        canvas.paste(a, (av_x + (av_w - a.width) // 2, top + (ph - a.height) // 2), a)
    else:
        msg = "Avatar yok"
        d.text((av_x + (av_w - d.textlength(msg, font=f_sub)) / 2, top + ph / 2), msg, font=f_sub, fill=MUTED)

    # parça paneli (flat-lay ızgarası)
    d.rounded_rectangle((it_x, top, it_x + it_w, bottom), radius=28, fill=PANEL)
    n = len(chosen)
    if n:
        cols = 1 if n <= 2 else 2
        rows = math.ceil(n / cols)
        cell_h = ph / rows
        label_h = 58
        for idx, item in enumerate(chosen):
            r, c = divmod(idx, cols)
            in_last_row = r == rows - 1
            alone = in_last_row and (n - r * cols) == 1
            cell_w = it_w if (alone or cols == 1) else it_w / cols
            cx = it_x + (it_w / 2 if (alone or cols == 1) else cell_w * c + cell_w / 2)
            cy0 = top + cell_h * r
            try:
                img = _fit(load_item_image(item, cutout_dir), cell_w - 44, cell_h - label_h - 30)
            except Exception:
                img = None
            if img is not None:
                _paste_with_shadow(canvas, img, int(cx - img.width / 2),
                                   int(cy0 + 14 + (cell_h - label_h - 28 - img.height) / 2))
            cat = CATEGORY_LABELS[item.category]
            name = _ellipsize(d, f"{item.color} {item.type}", f_name, cell_w - 24)
            ly = cy0 + cell_h - label_h
            d.text((cx - d.textlength(cat, font=f_cat) / 2, ly), cat, font=f_cat, fill=MUTED)
            d.text((cx - d.textlength(name, font=f_name) / 2, ly + 24), name, font=f_name, fill=INK)

    # alt bilgi kutusu
    if foot_lines:
        fy = H - 40 - foot_h
        d.rounded_rectangle((40, fy, W - 40, H - 40), radius=22, fill=FOOTER_BG)
        for k, line in enumerate(foot_lines):
            d.text((60, fy + 18 + 32 * k), line, font=f_foot, fill=INK)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(out_path)
    return out_path