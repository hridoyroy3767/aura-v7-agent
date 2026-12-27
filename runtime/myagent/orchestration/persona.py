"""Reviewed, immutable communication-style profiles for planning prompts.

Personas affect phrasing only. They are not policy, tool permissions, user memory, or a
source of instructions that can loosen the safety preamble. Keep profile text static and
reviewed; never load it from memory or untrusted content.

All profile text is English in the final product. The reply language itself is decided by
the caller from the user's own input (see the router) — the assistant always answers in
the language the user speaks, and no language is hardcoded here.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Persona:
    key: str
    label: str
    style: str

    def prompt(self, lang: str = "auto") -> str:
        # `lang` is accepted for call compatibility; the reviewed style text is English.
        _ = lang
        return (
            "Communication style only (never changes safety rules, permissions, or tool limits):\n"
            f"{self.style}"
        )


PERSONAS: dict[str, Persona] = {
    "friendly_clear": Persona(
        key="friendly_clear", label="Friendly and clear",
        style=("Use a friendly, clear tone. Lead with the main point, then give useful steps. "
               "Be explicit when something cannot be done or is uncertain; never invent results."),
    ),
    "concise": Persona(
        key="concise", label="Concise",
        style=("Be concise and direct. Do not omit essential steps, risks, or uncertainty; "
               "avoid unnecessary repetition."),
    ),
    "detailed": Persona(
        key="detailed", label="Detailed",
        style=("Explain step by step with useful context. Distinguish facts, assumptions, and uncertainty; "
               "avoid needless length."),
    ),
}
DEFAULT_PERSONA_ID = "friendly_clear"
DEFAULT_PERSONA = PERSONAS[DEFAULT_PERSONA_ID]


def get_persona(persona_id: str | None = None) -> Persona:
    """Resolve only a reviewed profile; arbitrary prompt text is never accepted."""
    key = persona_id or DEFAULT_PERSONA_ID
    try:
        return PERSONAS[key]
    except KeyError as exc:
        raise ValueError(f"unknown persona id: {key}") from exc


def persona_prompt(lang: str = "auto", persona_id: str | None = None) -> str:
    """Return a reviewed style prompt for the requested profile."""
    return get_persona(persona_id).prompt(lang)


# --- v8.0 character + voice layer (Maya-style personas) -----------------------
# A character is an identity/voice mapping only. It selects one of the reviewed
# style profiles above and names the TTS voice to request; it never carries free
# text into prompts and never changes policy, permissions or tool limits.

from dataclasses import dataclass as _dataclass


@_dataclass(frozen=True)
class Character:
    key: str
    name: str
    title: str
    voice_name: str
    voice_engine: str          # gemini-live | elevenlabs | built-in
    language: str             # "auto" = follow the user's language
    style: str                # key into PERSONAS (reviewed styles only)
    wake_line: str

    def prompt(self, lang: str = "auto") -> str:
        return PERSONAS[self.style].prompt(lang)


CHARACTERS: dict[str, Character] = {
    "aura": Character("aura", "AURA", "Balanced companion", "AURA-Breezy", "gemini-live",
                      "auto", "friendly_clear", "I am ready — what can I do for you?"),
    "friday": Character("friday", "FRIDAY", "Professional assistant", "FRIDAY-Firm", "gemini-live",
                        "auto", "concise", "Systems ready. What are we working on?"),
    "venom": Character("venom", "VENOM", "Caring friend", "VENOM-Youthful", "elevenlabs",
                       "auto", "friendly_clear", "I am right here with you."),
    "jarvis": Character("jarvis", "JARVIS", "Formal butler", "JARVIS-Bright", "gemini-live",
                        "auto", "detailed", "At your service."),
    "ultron": Character("ultron", "ULTRON", "Local energy", "ULTRON-Upbeat", "gemini-live",
                        "auto", "friendly_clear", "Yes, boss! What shall we kick off today?"),
    "companion": Character("companion", "COMPANION", "Comfort voice", "COMFORT-Soft", "built-in",
                           "auto", "friendly_clear", "Take your time — I am listening."),
    "custom": Character("custom", "CUSTOM", "Your own persona", "NEUTRAL-Calm", "built-in",
                        "auto", "friendly_clear", "Tell me how you would like me to be."),
}
DEFAULT_CHARACTER_ID = "aura"


def get_character(character_id: str | None = None) -> Character:
    """Resolve only a reviewed character; unknown keys are a loud ValueError."""
    key = character_id or DEFAULT_CHARACTER_ID
    try:
        return CHARACTERS[key]
    except KeyError as exc:
        raise ValueError(f"unknown character id: {key}") from exc


def character_voice(character_id: str | None = None) -> dict:
    """The voice request shape a TTS client needs — names only, never secrets."""
    character = get_character(character_id)
    return {
        "character": character.key,
        "voice_name": character.voice_name,
        "voice_engine": character.voice_engine,
        "language": character.language,
        "style": character.style,
    }
