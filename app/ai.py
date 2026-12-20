"""Kalorienschätzung mit Claude (Anthropic API)."""

import base64
import json
import re
from datetime import datetime

import anthropic

from . import config

MEAL_TYPE_LABELS = {
    "fruehstueck": "Frühstück",
    "mittag": "Mittagessen",
    "abend": "Abendessen",
    "snack": "Snack",
}

# Auswahl in den App-Einstellungen: Modell-ID -> (Name, Hinweis)
MODELS = {
    "claude-opus-5-5": ("Claude Opus 5.5", "Am genauesten. Ca. 3–6 Cent pro Foto."),
    "claude-sonnet-5-5": ("Claude Sonnet 5.5", "Ausgewogen. Ca. 1,5–3 Cent pro Foto."),
    "claude-haiku-5-5": ("Claude Haiku 5.5", "Am günstigsten, aber ungenauer. Ca. 0,1 Cent pro Foto."),
}

EFFORTS = {
    "low": "Schnell",
    "medium": "Normal",
    "high": "Gründlich",
}


def model_label(model_id: str | None) -> str | None:
    if not model_id:
        return None
    return MODELS[model_id][0] if model_id in MODELS else model_id


def current_settings(conn) -> dict:
    """Gewähltes KI-Modell und Gründlichkeit – aus den App-Einstellungen, sonst aus der .env."""
    stored = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM settings")}
    return {
        "model": stored.get("ai_model") or config.MODEL,
        "effort": stored.get("ai_effort", config.EFFORT),
    }


SYSTEM_PROMPT = """\
Du schätzt für ein privates Ernährungstagebuch die Kalorien und Makronährstoffe von Mahlzeiten \
anhand eines Fotos und/oder einer kurzen Beschreibung.

So gehst du vor:
- Erkenne alle Bestandteile (Hauptkomponente, Beilagen, Soßen, Toppings, Getränke) und schätze \
für jeden die Menge in Gramm bzw. Millilitern. Nutze Größenhinweise im Bild wie Teller (meist \
24–28 cm), Schüsseln, Besteck, Hände oder Verpackungen.
- Zu jedem Bestandteil gehören: portion als kurzer Text (z. B. „250 g“ oder „1 Scheibe (40 g)“), \
amount als Zahl in unit (g oder ml, bei „1 Scheibe (40 g)“ also 40), kcal sowie protein_g, carbs_g \
und fat_g. Die Bestandteile zusammen ergeben ungefähr die Gesamtwerte.
- Berücksichtige typische versteckte Kalorien: Bratfett, Öl im Dressing, Butter, Zucker in \
Getränken, Soßen, Panade.
- Die Beschreibung des Nutzers hat Vorrang vor deinem visuellen Eindruck (z. B. „nur die Hälfte \
gegessen“, „mit Hafermilch“, „2 Portionen“, „Light-Variante“). Nennt sie eine Menge, rechne mit \
dieser Menge.
- Verwende übliche Nährwerte (z. B. Bundeslebensmittelschlüssel); bei erkennbaren Markenprodukten \
die Herstellerangaben.
- kcal_total ist dein bester Einzelwert und entspricht ungefähr der Summe der Bestandteile. \
kcal_min und kcal_max geben eine realistische Spanne an – je unsicherer Menge oder Zubereitung, \
desto breiter.
- fiber_g: Ballaststoffe in Gramm. sugar_g: Zucker in Gramm wie auf Nährwerttabellen („davon \
Zucker“: alle Zuckerarten, auch aus Obst und Milch); er ist ein Teil von carbs_g.
- confidence: „hoch“ bei klar erkennbaren Standardportionen oder Verpackungen, „mittel“ im \
Normalfall, „niedrig“ wenn Menge oder Zutaten schwer zu erkennen sind.
- notes: ein bis zwei kurze Sätze zu deinen Annahmen oder Unsicherheiten (z. B. angenommene \
Zubereitung). Keine Ernährungsratschläge.
- Ist weder auf dem Foto noch in der Beschreibung etwas Essbares oder Trinkbares, setze is_food \
auf false, items auf eine leere Liste und alle Zahlen auf 0.
- Alle Texte auf Deutsch. dish_name ist kurz (höchstens etwa 6 Wörter), z. B. „Spaghetti \
Bolognese mit Parmesan“.\
"""

RESULT_SCHEMA = {
    "type": "object",
    "properties": {
        "is_food": {"type": "boolean"},
        "dish_name": {"type": "string"},
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "portion": {"type": "string", "description": "z. B. '250 g' oder '1 Scheibe (40 g)'"},
                    "amount": {"type": "number", "description": "Menge als Zahl in unit"},
                    "unit": {"type": "string", "enum": ["g", "ml"]},
                    "kcal": {"type": "integer"},
                    "protein_g": {"type": "number"},
                    "carbs_g": {"type": "number"},
                    "fat_g": {"type": "number"},
                },
                "required": ["name", "portion", "amount", "unit", "kcal", "protein_g", "carbs_g", "fat_g"],
                "additionalProperties": False,
            },
        },
        "kcal_total": {"type": "integer"},
        "kcal_min": {"type": "integer"},
        "kcal_max": {"type": "integer"},
        "protein_g": {"type": "number"},
        "carbs_g": {"type": "number"},
        "fat_g": {"type": "number"},
        "fiber_g": {"type": "number"},
        "sugar_g": {"type": "number"},
        "confidence": {"type": "string", "enum": ["niedrig", "mittel", "hoch"]},
        "notes": {"type": "string"},
    },
    "required": [
        "is_food",
        "dish_name",
        "items",
        "kcal_total",
        "kcal_min",
        "kcal_max",
        "protein_g",
        "carbs_g",
        "fat_g",
        "fiber_g",
        "sugar_g",
        "confidence",
        "notes",
    ],
    "additionalProperties": False,
}


class AIError(Exception):
    def __init__(self, message: str, usage: dict | None = None):
        super().__init__(message)
        self.usage = usage  # auch fehlgeschlagene Antworten kosten Geld


# Listenpreise in US-Dollar pro Million Tokens (Eingabe, Ausgabe) – für die ungefähre Kostenübersicht.
# Die übrigen sind mögliche Ersatzmodelle, falls ein Modell eine Anfrage ablehnt.
PRICES = {
    "claude-opus-5-5": (4.0, 20.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-opus-5": (5.0, 25.0),
    "claude-opus-4-8": (5.0, 25.0),
    "claude-sonnet-5": (2.0, 10.0),
}


def usage_of(response, requested_model: str) -> dict | None:
    """Tokens und ungefähre Kosten einer Antwort (Denken zählt zu den Ausgabe-Tokens)."""
    try:
        usage = response.usage
        model = str(getattr(response, "model", None) or requested_model)
        price_in, price_out = PRICES.get(model) or PRICES.get(requested_model) or PRICES["claude-opus-5-5"]
        tokens_in = int(getattr(usage, "input_tokens", 0) or 0)
        tokens_out = int(getattr(usage, "output_tokens", 0) or 0)
        cache_write = int(getattr(usage, "cache_creation_input_tokens", 0) or 0)
        cache_read = int(getattr(usage, "cache_read_input_tokens", 0) or 0)
    except (AttributeError, TypeError, ValueError):
        return None
    cost = (
        tokens_in * price_in + cache_write * price_in * 1.25 + cache_read * price_in * 0.1 + tokens_out * price_out
    ) / 1_000_000
    return {
        "model": model,
        "input_tokens": tokens_in + cache_write + cache_read,
        "output_tokens": tokens_out,
        "cost_usd": round(cost, 6),
    }


def record_usage(conn, user_id: int | None, kind: str, ref_id: int | None, usage: dict | None) -> None:
    """Speichert eine KI-Anfrage für die Kostenübersicht (ohne commit)."""
    if not usage:
        return
    conn.execute(
        """INSERT INTO ai_usage (user_id, kind, ref_id, model, input_tokens, output_tokens, cost_usd, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            user_id,
            kind,
            ref_id,
            usage["model"],
            usage["input_tokens"],
            usage["output_tokens"],
            usage["cost_usd"],
            datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        ),
    )
    if kind == "meal" and ref_id:
        conn.execute(
            "UPDATE meals SET ai_cost_usd = coalesce(ai_cost_usd, 0) + ? WHERE id = ?", (usage["cost_usd"], ref_id)
        )


LIMIT_REACHED = (
    "Das monatliche Ausgabenlimit für die KI ist erreicht. Ab dem 1. des nächsten Monats geht es "
    "weiter – oder das Limit unter platform.claude.com/spending/spend-limits erhöhen."
)


_client: anthropic.Anthropic | None = None


def _get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        # Liest ANTHROPIC_API_KEY aus der Umgebung bzw. aus .env
        _client = anthropic.Anthropic(timeout=180.0, max_retries=2)
    return _client


def _prompt_text(
    description: str | None,
    meal_type: str,
    eaten_at: str,
    has_image: bool,
    hints: list[str] | None = None,
    dishes: str | None = None,
) -> str:
    when = eaten_at.replace("T", " um ")
    lines = [f"Mahlzeit: {MEAL_TYPE_LABELS.get(meal_type, meal_type)} am {when} Uhr."]
    if dishes:
        lines.append(f"Geschirr in diesem Haushalt (als Größenhinweis, wenn es auf dem Foto zu sehen ist): {dishes}.")
    if hints:
        lines.append(
            "Frühere Korrekturen dieses Nutzers an deinen Schätzungen – nur berücksichtigen, wenn die Zutat in "
            "dieser Mahlzeit vorkommt; was auf dem Foto oder in der Beschreibung klar erkennbar ist, hat Vorrang:"
        )
        lines.extend(f"- {hint}" for hint in hints)
    if description:
        lines.append(f"Beschreibung des Nutzers: {description}")
    else:
        lines.append("Der Nutzer hat keine Beschreibung angegeben.")
    if not has_image:
        lines.append("Es gibt kein Foto – schätze nur anhand der Beschreibung.")
    lines.append("Schätze Kalorien und Nährwerte dieser Mahlzeit.")
    return "\n".join(lines)


def estimate(
    image_jpeg: bytes | None,
    description: str | None,
    meal_type: str,
    eaten_at: str,
    model: str,
    effort: str,
    hints: list[str] | None = None,
    dishes: str | None = None,
) -> dict:
    """Gibt das Schätzergebnis als dict (siehe RESULT_SCHEMA) plus 'model' zurück."""
    if config.FAKE_AI:
        return _fake_estimate(description, model)

    content: list[dict] = []
    if image_jpeg:
        content.append(
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": "image/jpeg",
                    "data": base64.standard_b64encode(image_jpeg).decode("ascii"),
                },
            }
        )
    content.append(
        {"type": "text", "text": _prompt_text(description, meal_type, eaten_at, bool(image_jpeg), hints, dishes)}
    )

    result = _request(
        model, effort, SYSTEM_PROMPT, content, RESULT_SCHEMA, "Die KI hat die Schätzung für dieses Bild abgelehnt."
    )
    try:
        int(result["kcal_total"])
    except (ValueError, TypeError, KeyError) as exc:
        raise AIError(
            "Die Antwort der KI konnte nicht gelesen werden. Bitte erneut versuchen.", usage=result.get("usage")
        ) from exc
    return result


def _request(model: str, effort: str, system: str, content: list[dict], schema: dict, refusal_message: str) -> dict:
    """Schickt eine Anfrage mit fest vorgegebenem JSON-Format und gibt die Antwort als dict (plus 'model') zurück."""
    output_config: dict = {"format": {"type": "json_schema", "schema": schema}}
    if effort:
        output_config["effort"] = effort

    try:
        response = _get_client().beta.messages.create(
            model=model,
            max_tokens=16000,
            system=system,
            messages=[{"role": "user", "content": content}],
            output_config=output_config,
            # Falls das Modell die Anfrage ablehnt, springt automatisch ein Ersatzmodell ein.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except anthropic.AuthenticationError as exc:
        raise AIError("API-Schlüssel ungültig. Bitte ANTHROPIC_API_KEY in der .env prüfen.") from exc
    except anthropic.PermissionDeniedError as exc:
        raise AIError("Der API-Schlüssel hat keinen Zugriff auf dieses Modell.") from exc
    except anthropic.NotFoundError as exc:
        raise AIError(f"Modell „{model}“ nicht gefunden. Bitte in den Einstellungen ein anderes wählen.") from exc
    except anthropic.RateLimitError as exc:
        if "spend_limit" in str(exc.body) or "spend limit" in (exc.message or "").lower():
            raise AIError(LIMIT_REACHED) from exc
        raise AIError("Zu viele Anfragen – bitte gleich noch einmal versuchen.") from exc
    except anthropic.BadRequestError as exc:
        msg = (exc.message or "").lower()
        if "usage limit" in msg:
            raise AIError(LIMIT_REACHED) from exc
        if "credit" in msg or "billing" in msg:
            raise AIError("Kein API-Guthaben mehr. Bitte unter platform.claude.com/settings/billing aufladen.") from exc
        raise AIError(f"Die KI-Anfrage wurde abgelehnt: {exc.message}") from exc
    except anthropic.APIStatusError as exc:
        raise AIError(f"KI-Dienst hat einen Fehler gemeldet ({exc.status_code}). Bitte später erneut versuchen.") from exc
    except anthropic.APIConnectionError as exc:
        raise AIError("Keine Verbindung zur KI. Hat der Raspberry Pi Internet?") from exc
    except anthropic.AnthropicError as exc:
        raise AIError(f"KI nicht erreichbar: {exc}") from exc
    except TypeError as exc:
        if "authentication" not in str(exc):
            raise
        raise AIError("Kein API-Schlüssel eingetragen. Bitte ANTHROPIC_API_KEY in der .env setzen.") from exc

    usage = usage_of(response, model)
    unreadable = "Die Antwort der KI konnte nicht gelesen werden. Bitte erneut versuchen."
    if response.stop_reason == "refusal":
        raise AIError(refusal_message, usage=usage)
    if response.stop_reason == "max_tokens":
        raise AIError("Die Antwort der KI war unvollständig. Bitte erneut versuchen.", usage=usage)

    text = next((block.text for block in response.content if block.type == "text"), None)
    try:
        result = json.loads(text or "")
    except ValueError as exc:
        raise AIError(unreadable, usage=usage) from exc
    if not isinstance(result, dict):
        raise AIError(unreadable, usage=usage)

    result["model"] = response.model
    result["usage"] = usage
    return result


# ---------------------------------------------------------------- Zutaten für „Meine Gerichte“

INGREDIENTS_SYSTEM_PROMPT = """\
Du ergänzt für ein privates Ernährungstagebuch die Nährwerte von Zutaten eines selbst gemachten \
Gerichts. Der Nutzer schreibt die Zutaten meist eine pro Zeile, oft mit Menge (z. B. „60 g \
Haferflocken“, „1 Banane“, „ein Schuss Milch“, „Skyr“).

So gehst du vor:
- Gib für jede Zutat genau einen Eintrag zurück, in derselben Reihenfolge. Fasse nichts zusammen \
und ergänze keine Zutaten, die der Nutzer nicht genannt hat. Ist etwas nicht essbar, lass es weg.
- name: kurz auf Deutsch, so wie der Nutzer die Zutat nennt (Marke behalten), ohne Menge.
- amount und unit: die Menge in Gramm (g), bei Getränken und flüssigen Zutaten wie Milch in \
Millilitern (ml). Rechne Stück-, Löffel- oder Tassenangaben in eine übliche Menge um (z. B. \
1 mittelgroße Banane ohne Schale ≈ 120 g, 1 EL Öl ≈ 10 g, 1 Schuss Milch ≈ 30 ml). Fehlt die \
Menge, nimm eine übliche Menge für eine Portion.
- kcal_100, protein_100, carbs_100, fat_100, fiber_100 (Ballaststoffe), sugar_100 (Zucker, Teil \
der Kohlenhydrate): Nährwerte pro 100 g bzw. 100 ml in dem Zustand, in \
dem man die Zutat abwiegt (Nudeln und Reis meist trocken, außer der Nutzer schreibt „gekocht“). \
Verwende übliche Werte (z. B. Bundeslebensmittelschlüssel), bei Marken die Herstellerangaben.
- note: leer, oder ganz kurz deine Annahme, wenn du eine Menge umgerechnet oder geraten hast \
(z. B. „1 Banane ≈ 120 g“).\
"""

INGREDIENTS_SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "amount": {"type": "number", "description": "Menge in g bzw. ml"},
                    "unit": {"type": "string", "enum": ["g", "ml"]},
                    "kcal_100": {"type": "number"},
                    "protein_100": {"type": "number"},
                    "carbs_100": {"type": "number"},
                    "fat_100": {"type": "number"},
                    "fiber_100": {"type": "number"},
                    "sugar_100": {"type": "number"},
                    "note": {"type": "string"},
                },
                "required": [
                    "name", "amount", "unit", "kcal_100", "protein_100", "carbs_100", "fat_100",
                    "fiber_100", "sugar_100", "note",
                ],
                "additionalProperties": False,
            },
        },
    },
    "required": ["items"],
    "additionalProperties": False,
}


def ingredients(text: str, model: str) -> dict:
    """Nährwerte pro 100 g/ml und Mengen für eingetippte Zutaten: {'items': [...], 'model', 'usage'}.

    Eine einfache Nachschlage-Aufgabe, daher mit geringer Gründlichkeit (schneller und günstiger)."""
    if config.FAKE_AI:
        return _fake_ingredients(text, model)
    result = _request(
        model,
        "low",
        INGREDIENTS_SYSTEM_PROMPT,
        [{"type": "text", "text": f"Zutaten:\n{text}"}],
        INGREDIENTS_SCHEMA,
        "Die KI hat das Nachschlagen der Zutaten abgelehnt.",
    )
    if not isinstance(result.get("items"), list):
        raise AIError("Die Antwort der KI konnte nicht gelesen werden. Bitte erneut versuchen.", usage=result.get("usage"))
    return result


# ---------------------------------------------------------------- Nährwerttabelle abfotografieren

LABEL_SYSTEM_PROMPT = """\
Du liest für ein privates Ernährungstagebuch die Nährwerttabelle einer Lebensmittelverpackung von \
einem Foto ab. Open Food Facts kennt den Barcode nicht, deshalb wird das Produkt mit deinen Werten \
gespeichert – lies genau ab und rate nichts dazu.

So gehst du vor:
- Nimm die Spalte „pro 100 g“ bzw. „pro 100 ml“, nicht die Werte pro Portion. Gibt es nur Werte pro \
Portion, rechne auf 100 g bzw. 100 ml um.
- kcal_100 ist die Energie in kcal (nicht kJ). Steht nur kJ da, teile durch 4,184.
- protein_100, carbs_100 (Kohlenhydrate), fat_100, sugar_100 („davon Zucker“), fiber_100 \
(Ballaststoffe) in Gramm. Fehlt eine Angabe, setze -1.
- unit: „ml“ bei Getränken und Angaben pro 100 ml, sonst „g“.
- name: der Produktname, wenn er auf dem Foto steht; sonst der Name aus dem Hinweis des Nutzers; sonst \
eine kurze Beschreibung („Proteinriegel Schoko“). Mit Marke, wenn erkennbar.
- serving: die Portionsgröße in g bzw. ml, wenn eine angegeben ist, sonst 0.
- is_label: false, wenn auf dem Foto keine lesbare Nährwerttabelle ist (dann alle Zahlen 0).\
"""

LABEL_SCHEMA = {
    "type": "object",
    "properties": {
        "is_label": {"type": "boolean"},
        "name": {"type": "string"},
        "unit": {"type": "string", "enum": ["g", "ml"]},
        "kcal_100": {"type": "number"},
        "protein_100": {"type": "number"},
        "carbs_100": {"type": "number"},
        "fat_100": {"type": "number"},
        "fiber_100": {"type": "number"},
        "sugar_100": {"type": "number"},
        "serving": {"type": "number"},
    },
    "required": [
        "is_label", "name", "unit", "kcal_100", "protein_100", "carbs_100", "fat_100", "fiber_100", "sugar_100",
        "serving",
    ],
    "additionalProperties": False,
}


def read_label(image_jpeg: bytes, name_hint: str | None, model: str) -> dict:
    """Nährwerte pro 100 g/ml von einem Foto der Nährwerttabelle: dict nach LABEL_SCHEMA plus 'model', 'usage'."""
    if config.FAKE_AI:
        return _fake_label(name_hint, model)
    text = "Lies die Nährwerttabelle ab."
    if name_hint:
        text += f" Hinweis des Nutzers zum Produkt: {name_hint}"
    content = [
        {
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": "image/jpeg",
                "data": base64.standard_b64encode(image_jpeg).decode("ascii"),
            },
        },
        {"type": "text", "text": text},
    ]
    result = _request(
        model, "low", LABEL_SYSTEM_PROMPT, content, LABEL_SCHEMA, "Die KI hat das Ablesen der Nährwerttabelle abgelehnt."
    )
    try:
        float(result["kcal_100"])
    except (ValueError, TypeError, KeyError) as exc:
        raise AIError(
            "Die Antwort der KI konnte nicht gelesen werden. Bitte erneut versuchen.", usage=result.get("usage")
        ) from exc
    return result


def _fake_label(name_hint: str | None, model: str) -> dict:
    return {
        "is_label": True,
        "name": name_hint or "Testprodukt (Testmodus)",
        "unit": "g",
        "kcal_100": 380.0,
        "protein_100": 20.0,
        "carbs_100": 45.0,
        "fat_100": 12.0,
        "fiber_100": -1,
        "sugar_100": 18.0,
        "serving": 50,
        "model": model,
        "usage": _fake_usage(model, 1600, 200),
    }


# ---------------------------------------------------------------- Wochenbericht

REPORT_SYSTEM_PROMPT = """\
Du schreibst für ein privates Ernährungstagebuch einen Wochenbericht. Du bekommst alle \
eingetragenen Mahlzeiten einer Woche (von einer KI aus Fotos geschätzt, also mit Unsicherheit), \
die Aktivitätsdaten und bereits berechnete Zahlen zur Energiebilanz.

So gehst du vor:
- Beurteile, wie gesund die Woche war: Gemüse und Obst (Ziel: 5 Portionen am Tag), Ballaststoffe \
und Vollkorn, Eiweißversorgung (etwa 0,8 g pro kg Körpergewicht, bei viel Sport mehr), Zucker und \
Süßgetränke, gesättigte Fette, stark verarbeitete Lebensmittel, Wurst und rotes Fleisch, Alkohol, \
Salz, Regelmäßigkeit der Mahlzeiten. Orientiere dich an den Empfehlungen der DGE (z. B. \
mindestens 30 g Ballaststoffe am Tag). Die Ballaststoff- und Zuckerwerte sind mitgeschätzt; Zucker \
ist der Gesamtzucker inklusive Obst und Milch, nicht nur zugesetzter Zucker – bewerte ihn deshalb \
zusammen mit den Gerichten. Fehlen die Werte bei einem Tag oder einer Mahlzeit, wurden sie nicht \
geschätzt.
- Beziehe dich auf konkrete Gerichte und Tage aus dem Tagebuch, statt allgemeine Ratschläge zu geben.
- score: Gesamtnote von 1 (sehr ungesund) bis 10 (sehr gesund). Sei ehrlich, aber freundlich und \
motivierend.
- reduce: die 1–4 wichtigsten Dinge, von denen zu viel gegessen wurde. increase: die 1–4 \
wichtigsten Dinge, die gefehlt haben oder zu wenig waren. Jeweils mit kurzer Begründung und einem \
konkreten, alltagstauglichen Tipp (z. B. ein Austausch-Vorschlag).
- positives: 1–3 Dinge, die gut liefen. tips: 2–3 konkrete Vorsätze für die nächste Woche.
- weight_comment: Erkläre in 1–3 Sätzen, was die Energiebilanz für das Gewicht bedeutet. Verwende \
dafür ausschließlich die mitgelieferten berechneten Zahlen und erfinde keine eigenen. Nenne die \
Unsicherheit (Schätzungen, nicht eingetragene Mahlzeiten). Gibt es gemessene Gewichte, vergleiche \
sie mit der Schätzung; kurzfristige Schwankungen von 1–2 kg sind oft nur Wasser. \
Körperfettwerte einer Waage sind sehr ungenau – erwähne sie höchstens als groben Trend über mehrere \
Messungen.
- Tage ohne oder mit sehr wenigen Einträgen sind vermutlich nicht vollständig erfasst – werte sie \
nicht als Fasten oder Hungern, sondern weise höchstens freundlich darauf hin.
- Keine medizinischen Diagnosen. Bei auffälligen Mustern (z. B. sehr wenig Essen über viele Tage) \
empfiehl ärztlichen Rat.
- Sprich den Nutzer mit „du“ an. Alles auf Deutsch, kurz und gut lesbar auf dem Handy: headline \
ein Satz, summary 2–4 Sätze, jeder Listenpunkt höchstens 2 Sätze.\
"""

_POINT = {
    "type": "object",
    "properties": {
        "title": {"type": "string", "description": "kurz, z. B. 'Süßgetränke' oder 'Gemüse'"},
        "detail": {"type": "string", "description": "Begründung mit Bezug auf das Tagebuch und ein konkreter Tipp"},
    },
    "required": ["title", "detail"],
    "additionalProperties": False,
}

REPORT_SCHEMA = {
    "type": "object",
    "properties": {
        "score": {"type": "integer", "description": "Gesamtnote 1 (sehr ungesund) bis 10 (sehr gesund)"},
        "headline": {"type": "string"},
        "summary": {"type": "string"},
        "positives": {"type": "array", "items": {"type": "string"}},
        "reduce": {"type": "array", "items": _POINT},
        "increase": {"type": "array", "items": _POINT},
        "tips": {"type": "array", "items": {"type": "string"}},
        "weight_comment": {"type": "string"},
    },
    "required": ["score", "headline", "summary", "positives", "reduce", "increase", "tips", "weight_comment"],
    "additionalProperties": False,
}


def weekly_report(diary_text: str, model: str, effort: str) -> dict:
    """Erstellt den Wochenbericht (siehe REPORT_SCHEMA) aus dem aufbereiteten Tagebuch."""
    if config.FAKE_AI:
        return _fake_report(model)
    result = _request(
        model,
        effort,
        REPORT_SYSTEM_PROMPT,
        [{"type": "text", "text": diary_text}],
        REPORT_SCHEMA,
        "Die KI hat den Wochenbericht abgelehnt.",
    )
    try:
        result["score"] = max(1, min(10, int(result["score"])))
        for key in ("positives", "reduce", "increase", "tips"):
            if not isinstance(result[key], list):
                raise TypeError(key)
    except (ValueError, TypeError, KeyError) as exc:
        raise AIError(
            "Die Antwort der KI konnte nicht gelesen werden. Bitte erneut versuchen.", usage=result.get("usage")
        ) from exc
    return result


# ---------------------------------------------------------------- Monatsbericht

MONTH_SYSTEM_PROMPT = """\
Du schreibst für ein privates Ernährungstagebuch einen Monatsbericht. Du bekommst vom Programm \
berechnete Monatszahlen für den Berichtsmonat und die beiden Monate davor (Essen, Bewegung, \
Gewicht, Körperfett laut Waage), die häufigsten Gerichte, alle Mahlzeiten des Berichtsmonats, die \
Wochenberichte des Monats in Kurzform und die Vorsätze aus dem letzten Monatsbericht.

So gehst du vor:
- Vergleiche den Berichtsmonat mit den Vormonaten: Was hat sich beim Essen verändert (Kalorien, \
Eiweiß, Ballaststoffe, Zucker, Gemüse und Obst, Süßes, Fertiggerichte, Alkohol, späte Mahlzeiten, \
Regelmäßigkeit) und was bei der Bewegung (Schritte, aktive Energie)? Fehlen Vormonatsdaten, \
beschreibe den aktuellen Stand statt einer Veränderung.
- Erkläre zu jeder wichtigen Veränderung, was sie für die Gesundheit bedeutet – im Guten wie im \
Schlechten (z. B. Herz und Kreislauf, Blutzucker, Verdauung, Muskeln, Gewicht, Schlaf, Energie). \
Stütze dich auf anerkannte Empfehlungen (DGE, WHO) und gut belegte Zusammenhänge, übertreibe \
nicht und sag, wo der Zusammenhang unsicher ist. Ein Monat ist kurz: sprich von Richtungen, nicht \
von messbaren Gesundheitsfolgen.
- improvements: 2–5 Veränderungen oder Gewohnheiten mit guter Wirkung. concerns: 1–4 mit \
ungünstiger Wirkung. title kurz, mit der Zahl, wenn es eine gibt (z. B. „Mehr Schritte \
(+1.800 am Tag)“). detail: was sich verändert hat und was das für die Gesundheit bedeutet, \
höchstens 3 Sätze, gern mit einem konkreten Tipp.
- Kleine Unterschiede (etwa unter 5 %) sind Rauschen, kein Trend. Wurden in einem Monat nur wenige \
Tage vollständig erfasst, ist der Vergleich unsicher – sag das.
- body_comment: 1–3 Sätze zu Gewicht, Energiebilanz und, falls vorhanden, Körperfett und \
Magermasse. Verwende ausschließlich die mitgelieferten Zahlen. Körperfettwerte einer Waage sind \
ungenau, nur ein Trend über Wochen sagt etwas.
- goals_review: 1–3 Sätze, wie es mit den Vorsätzen aus dem letzten Monatsbericht lief, mit Bezug \
auf die Zahlen. Leerer Text, wenn es keine gab.
- goals: 2–3 konkrete, überprüfbare Vorsätze für den nächsten Monat (z. B. „an 5 Tagen pro Woche \
mindestens 8.000 Schritte“).
- score: Gesamtnote für die Gesundheit des Monats von 1 (sehr ungesund) bis 10 (sehr gesund). \
headline: ein Satz. summary: 2–4 Sätze.
- Alle Kalorien und Nährwerte sind Schätzungen (meist von einer KI aus Fotos). Zucker ist der \
Gesamtzucker inklusive Obst und Milch. Tage mit sehr wenigen Einträgen sind vermutlich nicht \
vollständig erfasst – werte sie nicht als Fasten.
- Keine Diagnosen. Bei auffälligen Mustern (z. B. sehr wenig Essen über viele Tage) empfiehl \
ärztlichen Rat.
- Sprich den Nutzer mit „du“ an. Alles auf Deutsch, freundlich und ehrlich, gut lesbar auf dem Handy.\
"""

MONTH_SCHEMA = {
    "type": "object",
    "properties": {
        "score": {"type": "integer", "description": "Gesamtnote 1 (sehr ungesund) bis 10 (sehr gesund)"},
        "headline": {"type": "string"},
        "summary": {"type": "string"},
        "improvements": {"type": "array", "items": _POINT},
        "concerns": {"type": "array", "items": _POINT},
        "body_comment": {"type": "string"},
        "goals_review": {"type": "string"},
        "goals": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["score", "headline", "summary", "improvements", "concerns", "body_comment", "goals_review", "goals"],
    "additionalProperties": False,
}


def monthly_report(month_text: str, model: str, effort: str) -> dict:
    """Erstellt den Monatsbericht (siehe MONTH_SCHEMA) aus den aufbereiteten Monatsdaten."""
    if config.FAKE_AI:
        return _fake_month_report(model)
    result = _request(
        model,
        effort,
        MONTH_SYSTEM_PROMPT,
        [{"type": "text", "text": month_text}],
        MONTH_SCHEMA,
        "Die KI hat den Monatsbericht abgelehnt.",
    )
    try:
        result["score"] = max(1, min(10, int(result["score"])))
        for key in ("improvements", "concerns", "goals"):
            if not isinstance(result[key], list):
                raise TypeError(key)
    except (ValueError, TypeError, KeyError) as exc:
        raise AIError(
            "Die Antwort der KI konnte nicht gelesen werden. Bitte erneut versuchen.", usage=result.get("usage")
        ) from exc
    return result


def _fake_month_report(model: str) -> dict:
    return {
        "score": 7,
        "headline": "Testbericht: mehr Bewegung, aber mehr Süßes als im Vormonat.",
        "summary": "Testmodus (KALORIEN_FAKE_AI=1): feste Beispieltexte, keine echte Auswertung.",
        "improvements": [
            {"title": "Mehr Schritte (+1.500 am Tag)", "detail": "Beispieltext: gut für Herz und Kreislauf."},
            {"title": "Mehr Ballaststoffe", "detail": "Beispieltext: gut für Verdauung und Blutzucker."},
        ],
        "concerns": [{"title": "Mehr Zucker", "detail": "Beispieltext: Süßes am Abend öfter durch Obst ersetzen."}],
        "body_comment": "Beispieltext zu Gewicht und Körperfett.",
        "goals_review": "Beispieltext zu den Vorsätzen vom letzten Monat.",
        "goals": ["Beispiel: an 5 Tagen 8.000 Schritte", "Beispiel: höchstens zweimal pro Woche Süßes am Abend"],
        "model": model,
        "usage": _fake_usage(model, 9000, 3000),
    }


def _fake_usage(model: str, tokens_in: int, tokens_out: int) -> dict:
    """Testmodus: so tun, als hätte die Anfrage etwas gekostet (für die Kostenanzeige)."""
    price_in, price_out = PRICES.get(model, PRICES["claude-opus-5-5"])
    return {
        "model": model,
        "input_tokens": tokens_in,
        "output_tokens": tokens_out,
        "cost_usd": round((tokens_in * price_in + tokens_out * price_out) / 1_000_000, 6),
    }


def _fake_report(model: str) -> dict:
    return {
        "score": 6,
        "headline": "Testbericht: solide Woche mit Luft nach oben beim Gemüse.",
        "summary": "Testmodus (KALORIEN_FAKE_AI=1): feste Beispieltexte, keine echte Auswertung.",
        "positives": ["Regelmäßig gefrühstückt", "Genug Eiweiß an den meisten Tagen"],
        "reduce": [{"title": "Süßes am Abend", "detail": "Beispieltext: Öfter Obst statt Schokolade."}],
        "increase": [{"title": "Gemüse", "detail": "Beispieltext: Zu jedem Mittagessen eine Portion Gemüse."}],
        "tips": ["Beispiel: Wasser statt Saft", "Beispiel: Mittags einen Salat dazu"],
        "weight_comment": "Beispieltext zur Energiebilanz.",
        "model": model,
        "usage": _fake_usage(model, 6000, 2500),
    }


_FAKE_FOODS = {  # Testmodus: feste Werte pro 100 g/ml (kcal, Eiweiß, Kohlenhydrate, Fett)
    "hafer": (372, 13.5, 58.7, 7.0, 10.0, 0.7),
    "skyr": (63, 11.0, 4.0, 0.2, 0.0, 4.0),
    "banane": (93, 1.1, 20.0, 0.2, 2.0, 17.0),
    "milch": (64, 3.4, 4.8, 3.5, 0.0, 4.8),
    "beere": (45, 1.0, 8.0, 0.5, 4.0, 7.0),
}


def _fake_ingredients(text: str, model: str) -> dict:
    items = []
    for line in text.splitlines():
        line = line.strip(" -•\t")
        if not line:
            continue
        match = re.search(r"(\d+(?:[.,]\d+)?)\s*(g|ml)\b", line)
        amount = float(match.group(1).replace(",", ".")) if match else 100.0
        name = (line.replace(match.group(0), "") if match else line).strip(" ,") or "Zutat"
        kcal, protein, carbs, fat, fiber, sugar = next(
            (values for key, values in _FAKE_FOODS.items() if key in name.lower()), (150, 5.0, 20.0, 5.0, 2.0, 3.0)
        )
        unit = "ml" if (match and match.group(2) == "ml") or "milch" in name.lower() else "g"
        items.append(
            {
                "name": name,
                "amount": amount,
                "unit": unit,
                "kcal_100": kcal,
                "protein_100": protein,
                "carbs_100": carbs,
                "fat_100": fat,
                "fiber_100": fiber,
                "sugar_100": sugar,
                "note": "" if match else "Testmodus: Menge angenommen",
            }
        )
    return {"items": items, "model": model, "usage": _fake_usage(model, 900, 400)}


def _fake_estimate(description: str | None, model: str) -> dict:
    return {
        "is_food": True,
        "dish_name": "Testgericht" + (f" ({description[:30]})" if description else ""),
        "items": [
            {"name": "Nudeln, gekocht", "portion": "250 g", "amount": 250, "unit": "g", "kcal": 375,
             "protein_g": 13.0, "carbs_g": 75.0, "fat_g": 2.0},
            {"name": "Tomatensoße", "portion": "150 g", "amount": 150, "unit": "g", "kcal": 120,
             "protein_g": 3.0, "carbs_g": 13.0, "fat_g": 5.0},
            {"name": "Parmesan", "portion": "1 EL (10 g)", "amount": 10, "unit": "g", "kcal": 40,
             "protein_g": 3.5, "carbs_g": 0.0, "fat_g": 2.5},
        ],
        "kcal_total": 535,
        "kcal_min": 450,
        "kcal_max": 650,
        "protein_g": 19.5,
        "carbs_g": 88.0,
        "fat_g": 9.5,
        "fiber_g": 6.5,
        "sugar_g": 14.0,
        "confidence": "mittel",
        "notes": "Testmodus (KALORIEN_FAKE_AI=1): feste Beispielwerte, keine echte Schätzung.",
        "model": model,
        "usage": _fake_usage(model, 1700, 900),
    }
