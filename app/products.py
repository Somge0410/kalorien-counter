"""Verpackte Lebensmittel: Barcode aus einem Foto lesen und die Nährwerte bei Open Food Facts nachschlagen.

Open Food Facts ist eine freie Datenbank (openfoodfacts.org). Geschickt wird nur die Barcode-Nummer.
Ergebnisse werden in der Tabelle `products` zwischengespeichert, damit dieselbe Packung beim
nächsten Mal ohne Internet und sofort gefunden wird.
"""

import io
import json
import re
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

from PIL import Image, ImageOps

try:  # Barcode-Erkennung; ohne das Paket geht nur das Eintippen der Nummer
    import zxingcpp
except ImportError:  # pragma: no cover - nur, falls die Installation fehlgeschlagen ist
    zxingcpp = None

API_URL = "https://world.openfoodfacts.org/api/v2/product/{code}"
FIELDS = (
    "product_name,product_name_de,generic_name_de,brands,quantity,product_quantity,product_quantity_unit,"
    "serving_quantity,serving_quantity_unit,nutrition_data_per,nutriments"
)
USER_AGENT = "Kalorien-Tagebuch/1.0 (privates Projekt)"
KEEP_FOUND = timedelta(days=30)
KEEP_MISSING = timedelta(days=1)
KJ_PER_KCAL = 4.184


class ProductError(Exception):
    """Nachschlagen nicht möglich (z. B. keine Verbindung)."""


class NotFound(Exception):
    """Barcode unbekannt oder ohne Kalorienangabe."""


def clean_code(text: str) -> str | None:
    """Nur Ziffern; EAN-8, UPC-A (12), EAN-13 und GTIN-14 sind erlaubt."""
    digits = re.sub(r"\D", "", text or "")
    return digits if len(digits) in (8, 12, 13, 14) else None


def decode(image_bytes: bytes) -> str | None:
    """Liest den ersten Produkt-Barcode (EAN/UPC) aus einem Foto."""
    if zxingcpp is None:
        raise ProductError("Barcode-Erkennung ist auf dem Server nicht installiert – bitte die Nummer eintippen.")
    try:
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(image_bytes))).convert("L")
    except Exception as exc:  # Pillow wirft je nach Format verschiedene Fehler
        raise ProductError("Das Foto konnte nicht gelesen werden.") from exc
    fmt = zxingcpp.BarcodeFormat
    # Ab Version 3 gibt es die Gruppe EANUPC (EAN-13/-8, UPC-A/-E), davor nur einzeln mit |
    formats = fmt.EANUPC if hasattr(fmt, "EANUPC") else fmt.EAN13 | fmt.EAN8 | fmt.UPCA | fmt.UPCE
    candidates = [img]
    if max(img.size) > 2000:  # sehr große Fotos zusätzlich verkleinert probieren
        small = img.copy()
        small.thumbnail((1600, 1600))
        candidates.append(small)
    for candidate in candidates:
        for result in zxingcpp.read_barcodes(candidate, formats=formats):
            code = clean_code(result.text)
            if code:
                return code
    return None


def _number(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


def parse(code: str, raw: dict) -> dict | None:
    """Macht aus der Open-Food-Facts-Antwort ein schlankes Produkt (None ohne Kalorien)."""
    n = raw.get("nutriments") or {}
    kcal = _number(n.get("energy-kcal_100g"))
    if kcal is None:
        kj = _number(n.get("energy-kj_100g"))
        if kj is None and n.get("energy_unit", "kJ") == "kJ":
            kj = _number(n.get("energy_100g"))
        kcal = kj / KJ_PER_KCAL if kj is not None else None
    if kcal is None or kcal > 950:  # 950 kcal/100 g: mehr geht nicht (reines Fett ≈ 900)
        return None
    name = (raw.get("product_name_de") or raw.get("product_name") or raw.get("generic_name_de") or "").strip()
    brand = (raw.get("brands") or "").split(",")[0].strip()
    unit = "ml" if str(raw.get("nutrition_data_per", "")).lower().endswith("ml") else "g"
    package = _number(raw.get("product_quantity"))
    serving = _number(raw.get("serving_quantity"))
    return {
        "code": code,
        "name": name[:100] or f"Produkt {code}",
        "brand": brand[:60] or None,
        "unit": unit,
        "kcal_100": round(kcal, 1),
        "protein_100": _number(n.get("proteins_100g")),
        "carbs_100": _number(n.get("carbohydrates_100g")),
        "fat_100": _number(n.get("fat_100g")),
        "fiber_100": _number(n.get("fiber_100g")),
        "sugar_100": _number(n.get("sugars_100g")),
        "serving": round(serving) if serving and 1 <= serving <= 3000 else None,
        "package": round(package) if package and 1 <= package <= 10000 else None,
        # „400 g ℮“: das ℮ (Füllmengen-Zeichen) kommt oft als „e“ an
        "quantity": re.sub(r"\s*(℮|\be)\s*$", "", (raw.get("quantity") or "").strip())[:40] or None,
    }


def _fetch(code: str) -> dict | None:
    url = API_URL.format(code=code) + "?" + urllib.parse.urlencode({"fields": FIELDS})
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            body = response.read(2_000_000)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise ProductError(f"Open Food Facts hat einen Fehler gemeldet ({exc.code}).") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ProductError("Open Food Facts ist gerade nicht erreichbar. Hat der Pi Internet?") from exc
    try:
        data = json.loads(body)
    except ValueError as exc:
        raise ProductError("Die Antwort von Open Food Facts war unlesbar.") from exc
    if data.get("status") != 1 or not isinstance(data.get("product"), dict):
        return None
    return data["product"]


def from_label(code: str, label: dict, name_hint: str | None = None) -> dict | None:
    """Produkt aus einer abgelesenen Nährwerttabelle (siehe ai.read_label); None, wenn nichts lesbar war."""
    kcal = _number(label.get("kcal_100"))
    if not label.get("is_label") or kcal is None or kcal > 950:
        return None

    def per100(key: str) -> float | None:
        value = _number(label.get(key))
        return round(value, 1) if value is not None and value <= 100 else None  # -1 = fehlt

    serving = _number(label.get("serving"))
    name = " ".join(str(label.get("name") or name_hint or "").split())
    return {
        "code": code,
        "name": name[:100] or f"Produkt {code}",
        "brand": None,
        "unit": "ml" if label.get("unit") == "ml" else "g",
        "kcal_100": round(kcal, 1),
        "protein_100": per100("protein_100"),
        "carbs_100": per100("carbs_100"),
        "fat_100": per100("fat_100"),
        "fiber_100": per100("fiber_100"),
        "sugar_100": per100("sugar_100"),
        "serving": round(serving) if serving and 1 <= serving <= 3000 else None,
        "package": None,
        "quantity": None,
        "source": "foto",
    }


def save_own(conn: sqlite3.Connection, product: dict, user_id: int) -> None:
    """Eigenes Produkt dauerhaft speichern (ohne commit) – Open Food Facts überschreibt es nicht."""
    conn.execute(
        """INSERT INTO own_products (code, data_json, user_id) VALUES (?, ?, ?)
           ON CONFLICT(code) DO UPDATE SET data_json = excluded.data_json, user_id = excluded.user_id,
           created_at = datetime('now')""",
        (product["code"], json.dumps(product, ensure_ascii=False), user_id),
    )


def lookup(conn: sqlite3.Connection, code: str) -> dict:
    """Produkt zur Nummer: eigenes (abfotografiertes) Produkt, sonst aus dem Zwischenspeicher oder von
    Open Food Facts. Wirft NotFound/ProductError."""
    own = conn.execute("SELECT data_json FROM own_products WHERE code = ?", (code,)).fetchone()
    if own is not None:
        return json.loads(own["data_json"])
    row = conn.execute("SELECT data_json, fetched_at FROM products WHERE code = ?", (code,)).fetchone()
    now = datetime.now()
    if row is not None:
        age = now - datetime.fromisoformat(row["fetched_at"])
        product = json.loads(row["data_json"]) if row["data_json"] else None
        fresh = age < (KEEP_FOUND if product else KEEP_MISSING)
        if product is not None and "fiber_100" not in product:
            fresh = False  # aus einer älteren Version ohne Ballaststoffe/Zucker: neu holen
        if fresh:
            if product is None:
                raise NotFound(code)
            return product
    try:
        raw = _fetch(code)
    except ProductError:
        if row is not None and row["data_json"]:
            return json.loads(row["data_json"])  # lieber alte Werte als gar keine
        raise
    product = parse(code, raw) if raw else None
    conn.execute(
        """INSERT INTO products (code, data_json, fetched_at) VALUES (?, ?, ?)
           ON CONFLICT(code) DO UPDATE SET data_json = excluded.data_json, fetched_at = excluded.fetched_at""",
        (code, json.dumps(product, ensure_ascii=False) if product else None, now.isoformat(timespec="seconds")),
    )
    conn.commit()
    if product is None:
        raise NotFound(code)
    return product


def portion(product: dict, amount: float) -> dict:
    """Kalorien und Nährwerte für eine Menge in g bzw. ml."""
    factor = amount / 100

    def scaled(key: str) -> float | None:
        value = product.get(key)
        return round(value * factor, 1) if value is not None else None

    return {
        "kcal": round(product["kcal_100"] * factor),
        "protein_g": scaled("protein_100"),
        "carbs_g": scaled("carbs_100"),
        "fat_g": scaled("fat_100"),
        "fiber_g": scaled("fiber_100"),
        "sugar_g": scaled("sugar_100"),
    }


def title(product: dict) -> str:
    name, brand = product["name"], product.get("brand")
    if brand and brand.lower() not in name.lower():
        return f"{name} ({brand})"[:120]
    return name[:120]
