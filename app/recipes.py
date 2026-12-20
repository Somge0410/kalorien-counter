"""„Meine Gerichte“: eigene Gerichte aus Zutaten. Jede Zutat hat eine Standardmenge und Nährwerte
pro 100 g bzw. 100 ml (von Open Food Facts, von der KI nachgeschlagen oder selbst eingetragen).
Beim Eintragen werden nur die Mengen angepasst und die Werte ausgerechnet – ohne KI-Kosten.
"""

import math

MACROS = ("protein", "carbs", "fat", "fiber", "sugar")  # jeweils pro 100 g/ml in g
MAX_AMOUNT = 5000
MAX_KCAL_100 = 950  # mehr geht nicht (reines Fett ≈ 900 kcal pro 100 g)


def amount_text(amount: float, unit: str) -> str:
    return f"{round(amount, 1):g}".replace(".", ",") + f" {unit}"


def _number(value, low: float, high: float) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or not low <= number <= high:  # NaN oder außerhalb
        return None
    return round(number, 1)


def clean(ingredient: dict) -> dict:
    """Einheitliche Form einer Zutat (für das Speichern)."""
    code = "".join(ch for ch in str(ingredient.get("code") or "") if ch.isdigit())[:14]
    note = str(ingredient.get("note") or "").strip()[:200]
    return {
        "name": " ".join(str(ingredient.get("name") or "").split())[:80],
        "amount": _number(ingredient.get("amount"), 0, MAX_AMOUNT) or 0,
        "unit": "ml" if ingredient.get("unit") == "ml" else "g",
        "kcal_100": _number(ingredient.get("kcal_100"), 0, MAX_KCAL_100) or 0,
        **{f"{m}_100": _number(ingredient.get(f"{m}_100"), 0, 100) for m in MACROS},
        "source": ingredient.get("source") if ingredient.get("source") in ("ki", "barcode", "eigene") else "eigene",
        "code": code or None,
        "note": note or None,
    }


def from_ai(item: dict) -> dict | None:
    """Zutat aus der KI-Antwort; None, wenn sie unbrauchbar ist."""
    kcal = _number(item.get("kcal_100"), 0, MAX_KCAL_100)
    amount = _number(item.get("amount"), 0, MAX_AMOUNT)
    if kcal is None or not str(item.get("name") or "").strip():
        return None
    ingredient = clean({**item, "source": "ki", "code": None})
    ingredient["amount"] = amount if amount else 100
    return ingredient


def totals(ingredients: list[dict], amounts: list[float] | None = None) -> dict:
    """Kalorien, Nährwerte und Einzelposten für die Standardmengen oder die angegebenen Mengen.
    Zutaten mit Menge 0 werden übersprungen (diesmal weggelassen)."""
    if amounts is None:
        amounts = [ingredient["amount"] for ingredient in ingredients]
    kcal = 0
    macros: dict[str, float | None] = {f"{m}_g": None for m in MACROS}
    items = []
    for ingredient, amount in zip(ingredients, amounts):
        if amount <= 0:
            continue
        factor = amount / 100
        item_kcal = math.floor(ingredient["kcal_100"] * factor + 0.5)  # kaufmännisch runden, wie in der App
        kcal += item_kcal
        item = {
            "name": ingredient["name"],
            "portion": amount_text(amount, ingredient["unit"]),
            "amount": round(amount, 1),
            "unit": ingredient["unit"],
            "kcal": item_kcal,
        }
        for m in MACROS:
            value = ingredient.get(f"{m}_100")
            if value is not None:
                macros[f"{m}_g"] = (macros[f"{m}_g"] or 0) + value * factor
                item[f"{m}_g"] = round(value * factor, 1)
        items.append(item)
    return {
        "kcal": kcal,
        **{key: None if value is None else round(value, 1) for key, value in macros.items()},
        "items": items,
    }
