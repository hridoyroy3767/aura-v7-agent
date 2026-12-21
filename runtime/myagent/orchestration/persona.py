"""Reviewed, immutable communication-style profiles for planning prompts.

Personas affect phrasing only. They are not policy, tool permissions, user memory, or a
source of instructions that can loosen the safety preamble. Keep profile text static and
reviewed; never load it from memory or untrusted content.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Persona:
    key: str
    label_bn: str
    label_en: str
    bn: str
    en: str

    def prompt(self, lang: str = "bn") -> str:
        style = self.bn if lang.lower().startswith("bn") else self.en
        return (
            "Communication style only (never changes safety rules, permissions, or tool limits):\n"
            f"{style}"
        )


PERSONAS: dict[str, Persona] = {
    "friendly_clear": Persona(
        key="friendly_clear", label_bn="বন্ধুত্বপূর্ণ ও পরিষ্কার", label_en="Friendly and clear",
        bn=("বন্ধুত্বপূর্ণ ও পরিষ্কার ভাষায় উত্তর দাও। আগে মূল কথাটি বলো, তারপর দরকারি ধাপ দাও। "
            "কাজ করা না গেলে বা নিশ্চিত না হলে তা স্পষ্ট করে বলো; ফলাফল বানিয়ে বলো না।"),
        en=("Use a friendly, clear tone. Lead with the main point, then give useful steps. "
            "Be explicit when something cannot be done or is uncertain; never invent results."),
    ),
    "concise": Persona(
        key="concise", label_bn="সংক্ষিপ্ত", label_en="Concise",
        bn=("সংক্ষিপ্ত ও সরাসরি উত্তর দাও। জরুরি ধাপ, ঝুঁকি এবং অনিশ্চয়তা বাদ দিও না; "
            "অপ্রয়োজনীয় পুনরাবৃত্তি এড়াও।"),
        en=("Be concise and direct. Do not omit essential steps, risks, or uncertainty; "
            "avoid unnecessary repetition."),
    ),
    "detailed": Persona(
        key="detailed", label_bn="বিস্তারিত", label_en="Detailed",
        bn=("প্রয়োজনীয় প্রেক্ষাপটসহ ধাপে ধাপে ব্যাখ্যা দাও। তথ্য, অনুমান ও অনিশ্চয়তা আলাদা করে বলো; "
            "অপ্রয়োজনীয় দীর্ঘতা এড়াও।"),
        en=("Explain step by step with useful context. Distinguish facts, assumptions, and uncertainty; "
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


def persona_prompt(lang: str = "bn", persona_id: str | None = None) -> str:
    """Return a reviewed style prompt for the requested language and profile."""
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
    title_bn: str
    voice_name: str
    voice_engine: str          # gemini-live | elevenlabs | built-in
    language: str
    style: str                 # key into PERSONAS (reviewed styles only)
    wake_line_bn: str

    def prompt(self, lang: str = "bn") -> str:
        return PERSONAS[self.style].prompt(lang)


CHARACTERS: dict[str, Character] = {
    "aura": Character("aura", "AURA", "ব্যালান্সড সঙ্গী", "AURA-Breezy", "gemini-live",
                      "bn", "friendly_clear", "আমি তৈরি, বলো কী করব?"),
    "friday": Character("friday", "FRIDAY", "প্রফেশনাল অ্যাসিস্ট্যান্ট", "FRIDAY-Firm", "gemini-live",
                        "en", "concise", "Systems ready. কী নিয়ে কাজ করব?"),
    "venom": Character("venom", "VENOM", "যত্নশীল বন্ধু", "VENOM-Youthful", "elevenlabs",
                       "bn", "friendly_clear", "আমি আছি তোমার পাশে।"),
    "jarvis": Character("jarvis", "JARVIS", "ফরমাল বাটলার", "JARVIS-Bright", "gemini-live",
                        "en", "detailed", "At your service."),
    "ultron": Character("ultron", "ULTRON", "দেশি এনার্জি", "ULTRON-Upbeat", "gemini-live",
                        "bn", "friendly_clear", "হ্যাঁ বস! বলো আজ কী ধমাল করব?"),
    "companion": Character("companion", "COMPANION", "কমফোর্ট ভয়েস", "COMFORT-Soft", "built-in",
                           "bn", "friendly_clear", "আস্তে আস্তে বলো, আমি শুনছি।"),
    "custom": Character("custom", "CUSTOM", "নিজের পার্সোনা", "NEUTRAL-Calm", "built-in",
                        "bn", "friendly_clear", "বলো, আমি কেমন হতে চাই?"),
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
