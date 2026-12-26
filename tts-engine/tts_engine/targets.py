"""Choosing the voice for a language, and refusing when a voice cannot speak it.

A target is a language plus the voice that will speak it. The voice must cover
the language: a request for Arabic with an English voice is an error, never a
silent fallback to a language the listener did not ask for.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List, Optional, Sequence

from .models import Voice


class VoiceLanguageError(ValueError):
    """The chosen voice cannot speak the requested language."""


# Chinese needs a script tag, not a region: zh-Hans is Simplified, zh-Hant is
# Traditional, and the voices are tagged by region.
# When a language is requested without a region, prefer its main region's voice
# over the first one alphabetically (fr-FR, not fr-BE).
PRIMARY_REGION = {
    "ar": "EG", "en": "US", "fr": "FR", "de": "DE", "es": "ES", "pt": "BR",
    "zh": "CN", "tr": "TR", "ko": "KR", "ja": "JP", "ru": "RU", "it": "IT",
    "hi": "IN", "nl": "NL", "pl": "PL", "sv": "SE", "da": "DK", "fi": "FI",
    "nb": "NO", "cs": "CZ", "el": "GR", "he": "IL", "hu": "HU", "ro": "RO",
    "sk": "SK", "uk": "UA", "vi": "VN", "th": "TH", "id": "ID", "ms": "MY",
}

SCRIPT_ALIASES = {
    "zh-hans": "zh-cn",
    "zh-hant": "zh-tw",
}


def normalise_language(code: str) -> str:
    return (code or "").strip().replace("_", "-").lower()


def match_tag(language: str) -> str:
    """The tag to match voices against (zh-Hans -> zh-cn)."""
    want = normalise_language(language)
    return SCRIPT_ALIASES.get(want, want)


def covers(voice_locale: str, language: str) -> bool:
    """ar covers ar-EG; ar-EG covers only ar-EG; zh-Hans covers zh-CN, not zh-TW."""
    locale = normalise_language(voice_locale)
    want = match_tag(language)
    if not want:
        return False
    if locale == want or locale.startswith(want + "-"):
        return True
    # a bare "zh" request must not accept Traditional voices
    if want == "zh":
        return locale.startswith("zh-") and not locale.startswith("zh-tw") and not locale.startswith("zh-hk")
    return False


@dataclass(frozen=True)
class Target:
    language: str
    voice: str = ""

    def label(self) -> str:
        # the full tag, so ar-EG and ar-SA cannot land in the same directory
        return normalise_language(self.language)


def voices_for(voices: Iterable[Voice], language: str) -> List[Voice]:
    return [v for v in voices if covers(v.locale, language)]


def resolve_target(voices: Sequence[Voice], language: str, voice: Optional[str] = None) -> Target:
    """Pick the voice for a language, or refuse with a message that names why."""
    want = normalise_language(language)
    if not want:
        raise VoiceLanguageError("a language is required to choose a voice")
    available = voices_for(voices, want)
    if voice:
        chosen = next((v for v in voices if v.short_name == voice), None)
        if chosen is None:
            raise VoiceLanguageError(f"unknown voice {voice!r}")
        if not covers(chosen.locale, want):
            names = ", ".join(sorted({v.short_name for v in available})) or "none"
            raise VoiceLanguageError(
                f"voice {voice!r} speaks {chosen.locale}, not {want}. Voices for {want}: {names}")
        return Target(want, chosen.short_name)
    if not available:
        languages = sorted({v.language for v in voices})
        raise VoiceLanguageError(
            f"no voice covers {want}. Languages this provider offers: {', '.join(languages)}")
    primary = f"{want}-{PRIMARY_REGION.get(want, '')}".lower()
    available.sort(key=lambda v: (normalise_language(v.locale) != primary,
                                  normalise_language(v.locale), v.short_name))
    return Target(want, available[0].short_name)


def language_of(voice: Voice) -> str:
    return normalise_language(voice.locale)


# --- script checks: the engine speaks text, it does not translate -----------
_LANGUAGE_SCRIPT = {
    "ar": "arabic", "fa": "arabic", "ur": "arabic", "he": "hebrew",
    "ru": "cyrillic", "uk": "cyrillic", "bg": "cyrillic", "sr": "cyrillic",
    "el": "greek", "hi": "devanagari", "mr": "devanagari", "ne": "devanagari",
    "zh": "han", "ja": "han", "ko": "hangul", "th": "thai", "ka": "georgian",
    "hy": "armenian", "am": "ethiopic",
}


def script_of_language(locale: str) -> str:
    return _LANGUAGE_SCRIPT.get(normalise_language(locale).split("-")[0], "latin")


def _in(text: str, lo: int, hi: int) -> int:
    return sum(1 for ch in text if lo <= ord(ch) <= hi)


def dominant_script(text: str) -> str:
    """The script most of the letters in `text` are written in."""
    counts = {
        "arabic": _in(text, 0x0600, 0x06FF) + _in(text, 0x0750, 0x077F) + _in(text, 0xFB50, 0xFDFF),
        "hebrew": _in(text, 0x0590, 0x05FF),
        "cyrillic": _in(text, 0x0400, 0x04FF),
        "greek": _in(text, 0x0370, 0x03FF),
        "devanagari": _in(text, 0x0900, 0x097F),
        "han": _in(text, 0x4E00, 0x9FFF) + _in(text, 0x3040, 0x30FF),
        "hangul": _in(text, 0xAC00, 0xD7AF),
        "thai": _in(text, 0x0E00, 0x0E7F),
        "latin": sum(1 for ch in text if ch.isalpha() and ord(ch) < 0x0250),
    }
    best = max(counts, key=lambda k: counts[k])
    return best if counts[best] >= max(3, int(0.2 * sum(counts.values()))) else "unknown"


def check_text_matches_voice(text: str, voice_locale: str, voice_name: str = "") -> None:
    """Refuse to read Arabic text with an English voice, and say why.

    The engine speaks the text it is given; it does not translate. A mismatch
    here almost always means the caller expected translation.
    """
    text_script = dominant_script(text)
    voice_script = script_of_language(voice_locale)
    if text_script in ("unknown", voice_script):
        return
    raise VoiceLanguageError(
        f"the subtitle text is in {text_script} script but voice {voice_name or voice_locale!r} "
        f"speaks {voice_script} ({voice_locale}). The engine speaks the text it is given and does "
        f"not translate: give it subtitles already in the target language, or set "
        f"allow_script_mismatch to speak them anyway.")
