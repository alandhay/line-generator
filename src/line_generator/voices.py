"""ElevenLabs client helpers and character -> voice auto-assignment."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

from .models import Assignment, Character, Script, VoiceMap, VoiceSettings


class MissingApiKey(RuntimeError):
    pass


def get_client():
    """Build an ElevenLabs client from ELEVENLABS_API_KEY (.env is honoured)."""
    load_dotenv()
    key = os.environ.get("ELEVENLABS_API_KEY")
    if not key:
        raise MissingApiKey(
            "ELEVENLABS_API_KEY is not set. Copy .env.example to .env and add your key."
        )
    from elevenlabs.client import ElevenLabs

    return ElevenLabs(api_key=key)


@dataclass
class VoiceInfo:
    voice_id: str
    name: str
    labels: dict[str, str] = field(default_factory=dict)
    description: str = ""
    category: str = ""

    @property
    def haystack(self) -> str:
        bits = [self.name, self.description, self.category, *self.labels.values()]
        return " ".join(b for b in bits if b).lower()


def list_voices(client) -> list[VoiceInfo]:
    resp = client.voices.get_all()
    out: list[VoiceInfo] = []
    for v in resp.voices:
        out.append(
            VoiceInfo(
                voice_id=v.voice_id,
                name=v.name or "",
                labels=dict(v.labels or {}),
                description=v.description or "",
                category=getattr(v, "category", "") or "",
            )
        )
    return out


# Words that carry the same meaning across our hints and ElevenLabs' labels.
_SYNONYMS: dict[str, tuple[str, ...]] = {
    "male": ("male", "man"),
    "female": ("female", "woman"),
    "old": ("old", "mature", "wise", "elderly", "aged"),
    "middle-aged": ("middle-aged", "middle aged"),
    "young": ("young", "youthful"),
    "british": ("british", "english", "uk", "received pronunciation"),
    "american": ("american", "us"),
    "deep": ("deep", "resonant", "husky", "low"),
    "solemn": ("solemn", "serious", "grave", "calm", "steady"),
    "intense": ("intense", "energetic", "confident", "dramatic", "expressive"),
    "warm": ("warm", "comforting", "smooth"),
}


def _score(character: Character, voice: VoiceInfo) -> float:
    """Cheap lexical match between a character's hints and a voice's metadata."""
    hay = voice.haystack
    hints = character.voice_hints
    score = 0.0

    # Gender is close to a hard constraint — weight it heavily.
    if hints.gender:
        want = hints.gender.lower()
        if any(s in hay for s in _SYNONYMS.get(want, (want,))):
            score += 10.0
        else:
            other = "female" if want == "male" else "male"
            if any(s in hay for s in _SYNONYMS.get(other, (other,))):
                score -= 8.0

    for weight, hint in ((4.0, hints.age), (3.0, hints.accent)):
        if not hint:
            continue
        want = hint.lower()
        if any(s in hay for s in _SYNONYMS.get(want, (want,))):
            score += weight

    for word in (hints.tone or "").replace(",", " ").split():
        word = word.strip().lower()
        if not word:
            continue
        if any(s in hay for s in _SYNONYMS.get(word, (word,))):
            score += 1.5

    return score


def auto_assign(
    script: Script,
    voices: list[VoiceInfo],
    existing: VoiceMap | None = None,
) -> VoiceMap:
    """Give every character a distinct voice, best match first.

    Characters are handled in order of how confidently they can be matched, so a
    character with strong hints wins its ideal voice before a vaguer one takes it.
    """
    vmap = existing.model_copy(deep=True) if existing else VoiceMap()
    if not voices:
        raise RuntimeError("no voices available in your ElevenLabs library")

    taken = {a.voice_id for a in vmap.assignments.values()}
    pending = [c for c in script.characters if c.id not in vmap.assignments]

    ranked = {c.id: sorted(voices, key=lambda v: -_score(c, v)) for c in pending}
    # Confidence = gap between a character's best and second-best voice.
    def confidence(c: Character) -> float:
        r = ranked[c.id]
        top = _score(c, r[0])
        second = _score(c, r[1]) if len(r) > 1 else top
        return -(top + (top - second))

    for character in sorted(pending, key=confidence):
        pick = next((v for v in ranked[character.id] if v.voice_id not in taken), None)
        if pick is None:  # more characters than voices — reuse the best match
            pick = ranked[character.id][0]
        taken.add(pick.voice_id)
        vmap.assignments[character.id] = Assignment(
            voice_id=pick.voice_id,
            voice_name=pick.name,
            settings=_settings_for(character),
        )
    return vmap


def _settings_for(character: Character) -> VoiceSettings:
    """Nudge delivery from the character's tone hints."""
    tone = (character.voice_hints.tone or "").lower()
    s = VoiceSettings()
    if any(w in tone for w in ("solemn", "grave", "deep", "calm")):
        s.stability, s.style, s.speed = 0.6, 0.2, 0.92
    if any(w in tone for w in ("intense", "urgent", "expressive", "dramatic")):
        s.stability, s.style, s.speed = 0.35, 0.45, 1.02
    return s
