"""Bestandteile einer Mahlzeit („Kichererbsen · 100 g · 120 kcal“): Menge einzelner Zutaten nachträglich ändern.

Beim ersten Ändern werden die Ausgangswerte jeder Zutat als „base“ festgehalten. Jede neue Menge wird aus diesen
Ausgangswerten gerechnet – so ergibt das Zurückstellen wieder genau die alten Werte. Die Mahlzeit ändert sich um
den Unterschied der Zutat; eine von Hand korrigierte Kalorienzahl bleibt dabei bis auf diesen Unterschied erhalten.

Ältere Schätzungen haben keine Nährwerte pro Zutat. Dann bekommt jede Zutat den Anteil an den Nährwerten der
Mahlzeit, der ihrem Anteil an den Kalorien entspricht (gleiche Zusammensetzung wie das ganze Gericht).
"""

import math
import re

MACROS = ("protein_g", "carbs_g", "fat_g", "fiber_g", "sugar_g")
MAX_AMOUNT = 5000  # g bzw. ml
MAX_FACTOR = 20  # Zutaten ohne Grammangabe („1 Stück“): Vielfaches der geschätzten Menge
UNITS = ("g", "ml")

_AMOUNT = re.compile(r"(\d+(?:[.,]\d+)?)\s*(kg|g|ml|l)\b", re.IGNORECASE)
_TIMES = re.compile(r"×\s*(\d+(?:[.,]\d+)?)\s*$")


def _num(value, high: float) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value != value or not 0 <= value <= high:
        return None
    return float(value)


def amount_text(amount: float, unit: str) -> str:
    return f"{round(amount, 1):g}".replace(".", ",") + f" {unit}"


def factor_text(factor: float) -> str:
    return f"{round(factor, 2):g}".replace(".", ",")


def parse_amount(portion) -> tuple[float, str] | None:
    """Menge in g bzw. ml aus dem Portionstext: „250 g“, „1 Scheibe (40 g)“, „0,3 l“, „250 g × 0,5“."""
    text = str(portion or "").strip()
    factor = 1.0
    times = _TIMES.search(text)
    if times:
        factor = float(times.group(1).replace(",", "."))
        text = text[: times.start()]
    found = _AMOUNT.findall(text)
    if not found:
        return None
    number, unit = found[-1]  # bei „1 Scheibe (40 g)“ zählt die Grammzahl
    value = float(number.replace(",", "."))
    unit = unit.lower()
    if unit in ("kg", "l"):
        value *= 1000
        unit = "g" if unit == "kg" else "ml"
    value = round(value * factor, 1)
    return (value, unit) if 0 < value <= MAX_AMOUNT else None


def clean_ai(items) -> list[dict]:
    """Bestandteile aus der KI-Antwort: Menge und Nährwerte nur, wenn sie brauchbar sind."""
    out = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        clean = {
            "name": str(item.get("name") or "").strip()[:120],
            "portion": str(item.get("portion") or "").strip()[:80],
            "kcal": max(0, int(round(_num(item.get("kcal"), 20000) or 0))),
        }
        amount = _num(item.get("amount"), MAX_AMOUNT)
        if amount and item.get("unit") in UNITS:
            clean["amount"] = round(amount, 1)
            clean["unit"] = item["unit"]
        for key in MACROS:
            value = _num(item.get(key), 1000)
            if value is not None:
                clean[key] = round(value, 1)
        out.append(clean)
    return out


def _base(item: dict) -> dict:
    """Ausgangsmenge (wie geschätzt): aus „base“, sonst aus Menge/Einheit oder dem Portionstext."""
    if isinstance(item.get("base"), dict):
        return item["base"]
    amount = _num(item.get("amount"), 10 * MAX_AMOUNT)
    if amount and item.get("unit") in UNITS:
        found = (amount, item["unit"])
    else:
        found = parse_amount(item.get("portion"))
    amount, unit = found if found else (1.0, "x")  # „1 Stück“: als Vielfaches der Portion
    base = {"amount": amount, "unit": unit, "portion": item.get("portion") or "", "kcal": item.get("kcal") or 0}
    for key in MACROS:
        if _num(item.get(key), 1000) is not None:
            base[key] = item[key]
    return base


def name_key(name: str) -> str:
    """Vereinheitlichter Name zum Wiedererkennen: „Kichererbsen, gekocht (Dose)“ → „kichererbsen“."""
    text = re.sub(r"\([^)]*\)", " ", str(name or "")).split(",")[0]
    return " ".join(text.casefold().split())[:80]


def add(meal, items: list[dict], new_items: list[dict], extra: dict | None = None) -> dict:
    """Nachträglich ergänzte Zutaten anhängen (mit `extra`, z. B. add_id, added_by). Gibt die neuen Werte der
    Mahlzeit zurück, items wird geändert."""
    _materialize(items, meal)
    result = {"kcal": meal["kcal"] or 0, **{key: meal[key] for key in MACROS}}
    for item in new_items:
        item = {**item, **(extra or {})}
        base = {"amount": item["amount"], "unit": item["unit"], "portion": item["portion"], "kcal": item["kcal"]}
        for key in MACROS:
            if key in item:
                base[key] = item[key]
                if result[key] is not None:
                    result[key] = round(result[key] + item[key], 1)
        result["kcal"] += item["kcal"]
        items.append({**item, "base": base, "added": True, "changed": False})
    return result


def remove(meal, items: list[dict], index: int) -> dict:
    """Eine ergänzte Zutat wieder entfernen. Gibt die neuen Werte der Mahlzeit zurück, items wird geändert."""
    item = items[index]
    if not item.get("added"):
        raise ValueError("Nur ergänzte Zutaten lassen sich entfernen – andere bitte „weglassen“.")
    result = {"kcal": max(0, (meal["kcal"] or 0) - (item.get("kcal") or 0))}
    for key in MACROS:
        result[key] = meal[key]
        if meal[key] is not None and item.get(key) is not None:
            result[key] = max(0.0, round(meal[key] - item[key], 1))
    items.pop(index)
    return result


def corrections(items: list[dict]) -> list[dict]:
    """Was der Nutzer an den Zutaten geändert hat – zum Lernen für künftige Schätzungen."""
    out = []
    for item in items:
        base = item.get("base")
        if not isinstance(base, dict) or not (item.get("changed") or item.get("added")):
            continue
        amount = item.get("factor", 1.0) if base.get("unit") == "x" else item.get("amount", 0)
        out.append(
            {
                "name": item.get("name") or "",
                "unit": base.get("unit") or "g",
                "base_amount": 0 if item.get("added") else base.get("amount") or 0,
                "amount": amount or 0,
            }
        )
    return out


def view(item: dict) -> dict:
    """Bestandteil für die Anzeige: dazu aktuelle Menge, Einheit und Ausgangswerte zum Ändern."""
    base = _base(item)
    amount = item.get("amount") if isinstance(item.get("base"), dict) else base["amount"]
    if base["unit"] == "x":
        amount = item.get("factor", 1.0) if isinstance(item.get("base"), dict) else 1.0
    return {
        "name": item.get("name") or "",
        "portion": item.get("portion") or "",
        "kcal": item.get("kcal") or 0,
        "amount": amount,
        "unit": base["unit"],
        "base_amount": base["amount"],
        "base_kcal": base["kcal"],
        "base_portion": base["portion"],
        "changed": bool(item.get("changed")),
        "added": bool(item.get("added")),
        "added_by": item.get("added_by") if item.get("added") else None,
        "add_id": item.get("add_id") if item.get("added") else None,
        "removed": amount == 0,
    }


def _materialize(items: list[dict], meal) -> None:
    """Ausgangswerte aller Zutaten festhalten (beim ersten Ändern) – fehlende Nährwerte anteilig."""
    total_kcal = sum(item.get("kcal") or 0 for item in items if not isinstance(item.get("base"), dict))
    for item in items:
        if isinstance(item.get("base"), dict):
            continue
        base = _base(item)
        for key in MACROS:
            if key not in base and meal[key] is not None:
                share = (item.get("kcal") or 0) / total_kcal if total_kcal else 0
                base[key] = round(meal[key] * share, 1)
        item["base"] = base
        if base["unit"] == "x":
            item["factor"] = 1.0
        else:
            item["amount"], item["unit"] = base["amount"], base["unit"]
        for key in MACROS:
            if key in base:
                item[key] = base[key]


def set_amount(meal, items: list[dict], index: int, amount: float) -> dict:
    """Neue Menge für eine Zutat (0 = weglassen). Gibt die neuen Werte der Mahlzeit zurück, items wird geändert."""
    _materialize(items, meal)
    item = items[index]
    base = item["base"]
    limit = MAX_FACTOR if base["unit"] == "x" else max(MAX_AMOUNT, base["amount"])
    if not 0 <= amount <= limit:
        raise ValueError(f"Die Menge muss zwischen 0 und {limit:g} liegen.")
    factor = amount / base["amount"] if base["amount"] else 0
    same = abs(amount - base["amount"]) < 1e-9

    new_kcal = int(math.floor(base["kcal"] * factor + 0.5))
    result = {"kcal": max(0, (meal["kcal"] or 0) + new_kcal - (item.get("kcal") or 0))}
    for key in MACROS:
        if meal[key] is None:
            result[key] = None
            continue
        new = round(base[key] * factor, 1) if key in base else None
        old = item.get(key)
        if new is None or old is None:
            result[key] = meal[key]
            continue
        result[key] = max(0.0, round(meal[key] + new - old, 1))
        item[key] = new

    item["kcal"] = new_kcal
    if base["unit"] == "x":
        item["factor"] = round(amount, 2)
        item["portion"] = base["portion"] if same else (
            "weggelassen" if amount == 0 else f"{base['portion']} × {factor_text(amount)}".strip()
        )
    else:
        item["amount"] = round(amount, 1)
        item["portion"] = base["portion"] if same else ("weggelassen" if amount == 0 else amount_text(amount, base["unit"]))
    item["changed"] = not same
    return result


def scale(item: dict, factor: float) -> None:
    """Eine Zutat × factor (für eine andere Portion beim Teilen oder Nochmal-Essen)."""
    if _num(item.get("amount"), 10 * MAX_AMOUNT) is not None:
        item["amount"] = round(item["amount"] * factor, 1)
    for key in MACROS:
        if _num(item.get(key), 10000) is not None:
            item[key] = round(item[key] * factor, 1)
    base = item.get("base")
    if isinstance(base, dict):  # „factor“ (Zutaten ohne Gramm) bezieht sich auf base und bleibt gleich
        base["kcal"] = round((base.get("kcal") or 0) * factor)
        if base.get("unit") != "x" and _num(base.get("amount"), 10 * MAX_AMOUNT):
            base["amount"] = round(base["amount"] * factor, 1)
        for key in MACROS:
            if _num(base.get(key), 10000) is not None:
                base[key] = round(base[key] * factor, 1)
        if base.get("portion"):
            base["portion"] = f"{base['portion']} × {factor_text(factor)}"
