"""Fotos verkleinern, drehen, ohne Metadaten (GPS usw.) als JPEG speichern."""

import io
import math
import shutil
import uuid

from PIL import Image, ImageOps

from . import config

try:  # iPhone-HEIC-Fotos, falls das optionale Paket pillow-heif installiert ist
    from pillow_heif import register_heif_opener

    register_heif_opener()
except ImportError:
    pass

# Claude verarbeitet Bilder bis ~1,15 Megapixel ohne weitere Verkleinerung.
MAX_EDGE = 1568
MAX_PIXELS = 1_150_000
THUMB_EDGE = 480


class ImageError(Exception):
    pass


def _to_rgb(img: Image.Image) -> Image.Image:
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        background = Image.new("RGB", rgba.size, "white")
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    return img.convert("RGB")


def to_jpeg(data: bytes) -> bytes:
    """Bild für die KI aufbereiten, ohne es zu speichern (gedreht, verkleinert, ohne Metadaten)."""
    try:
        img = _to_rgb(ImageOps.exif_transpose(Image.open(io.BytesIO(data))))
    except Exception as exc:  # Pillow wirft je nach Format verschiedene Fehler
        raise ImageError("Das Bild konnte nicht gelesen werden. Bitte als JPG oder PNG hochladen.") from exc
    width, height = img.size
    scale = min(1.0, MAX_EDGE / max(width, height), math.sqrt(MAX_PIXELS / (width * height)))
    if scale < 1.0:
        img = img.resize((max(1, int(width * scale)), max(1, int(height * scale))), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    img.save(out, "JPEG", quality=90)
    return out.getvalue()


def save_upload(data: bytes) -> str:
    """Speichert Bild + Vorschaubild und gibt den Dateinamen zurück."""
    try:
        img = Image.open(io.BytesIO(data))
        img = ImageOps.exif_transpose(img)
        img = _to_rgb(img)
    except Exception as exc:  # Pillow wirft je nach Format verschiedene Fehler
        raise ImageError(
            "Das Bild konnte nicht gelesen werden. Bitte als JPG oder PNG hochladen."
        ) from exc

    width, height = img.size
    scale = min(1.0, MAX_EDGE / max(width, height), math.sqrt(MAX_PIXELS / (width * height)))
    if scale < 1.0:
        img = img.resize(
            (max(1, int(width * scale)), max(1, int(height * scale))), Image.Resampling.LANCZOS
        )

    stem = uuid.uuid4().hex
    config.IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    img.save(config.IMAGE_DIR / f"{stem}.jpg", "JPEG", quality=85, optimize=True)

    thumb = img.copy()
    thumb.thumbnail((THUMB_EDGE, THUMB_EDGE), Image.Resampling.LANCZOS)
    thumb.save(config.IMAGE_DIR / f"{stem}_t.jpg", "JPEG", quality=80, optimize=True)
    return f"{stem}.jpg"


def thumb_name(image_file: str) -> str:
    return image_file.replace(".jpg", "_t.jpg")


def copy(image_file: str | None) -> str | None:
    """Kopiert ein Foto samt Vorschaubild (für „Nochmal essen“) und gibt den neuen Namen zurück."""
    if not image_file or not (config.IMAGE_DIR / image_file).is_file():
        return None
    stem = uuid.uuid4().hex
    shutil.copyfile(config.IMAGE_DIR / image_file, config.IMAGE_DIR / f"{stem}.jpg")
    thumb = config.IMAGE_DIR / thumb_name(image_file)
    if thumb.is_file():
        shutil.copyfile(thumb, config.IMAGE_DIR / f"{stem}_t.jpg")
    return f"{stem}.jpg"


def delete(image_file: str | None) -> None:
    if not image_file:
        return
    for name in (image_file, thumb_name(image_file)):
        (config.IMAGE_DIR / name).unlink(missing_ok=True)
