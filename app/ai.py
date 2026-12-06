"""Kalorienschätzung mit Claude (Anthropic API)."""

import base64
import json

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


SYSTEM_PROMPT = """\
Du schätzt für ein privates Ernährungstagebuch die Kalorien und Makronährstoffe von Mahlzeiten \
anhand eines Fotos und/oder einer kurzen Beschreibung.

So gehst du vor:
- Erkenne alle Bestandteile (Hauptkomponente, Beilagen, Soßen, Toppings, Getränke) und schätze \
für jeden die Menge in Gramm bzw. Millilitern. Nutze Größenhinweise im Bild wie Teller (meist \
24–28 cm), Schüsseln, Besteck, Hände oder Verpackungen.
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
                    "kcal": {"type": "integer"},
                },
                "required": ["name", "portion", "kcal"],
                "additionalProperties": False,
            },
        },
        "kcal_total": {"type": "integer"},
        "kcal_min": {"type": "integer"},
        "kcal_max": {"type": "integer"},
        "protein_g": {"type": "number"},
        "carbs_g": {"type": "number"},
        "fat_g": {"type": "number"},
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
        "confidence",
        "notes",
    ],
    "additionalProperties": False,
}


class AIError(Exception):
    pass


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


def _prompt_text(description: str | None, meal_type: str, eaten_at: str, has_image: bool) -> str:
    when = eaten_at.replace("T", " um ")
    lines = [f"Mahlzeit: {MEAL_TYPE_LABELS.get(meal_type, meal_type)} am {when} Uhr."]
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
    content.append({"type": "text", "text": _prompt_text(description, meal_type, eaten_at, bool(image_jpeg))})

    output_config: dict = {"format": {"type": "json_schema", "schema": RESULT_SCHEMA}}
    if effort:
        output_config["effort"] = effort

    try:
        response = _get_client().beta.messages.create(
            model=model,
            max_tokens=16000,
            system=SYSTEM_PROMPT,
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

    if response.stop_reason == "refusal":
        raise AIError("Die KI hat die Schätzung für dieses Bild abgelehnt.")
    if response.stop_reason == "max_tokens":
        raise AIError("Die Antwort der KI war unvollständig. Bitte erneut versuchen.")

    text = next((block.text for block in response.content if block.type == "text"), None)
    try:
        result = json.loads(text or "")
        int(result["kcal_total"])
    except (ValueError, TypeError, KeyError) as exc:
        raise AIError("Die Antwort der KI konnte nicht gelesen werden. Bitte erneut versuchen.") from exc

    result["model"] = response.model
    return result


def _fake_estimate(description: str | None, model: str) -> dict:
    return {
        "is_food": True,
        "dish_name": "Testgericht" + (f" ({description[:30]})" if description else ""),
        "items": [
            {"name": "Nudeln, gekocht", "portion": "250 g", "kcal": 375},
            {"name": "Tomatensoße", "portion": "150 g", "kcal": 120},
            {"name": "Parmesan", "portion": "10 g", "kcal": 40},
        ],
        "kcal_total": 535,
        "kcal_min": 450,
        "kcal_max": 650,
        "protein_g": 19.5,
        "carbs_g": 88.0,
        "fat_g": 9.5,
        "confidence": "mittel",
        "notes": "Testmodus (KALORIEN_FAKE_AI=1): feste Beispielwerte, keine echte Schätzung.",
        "model": model,
    }
