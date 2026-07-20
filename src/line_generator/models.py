"""Data model for the JSON script format and the voice-mapping file."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, model_validator

# --- script format -----------------------------------------------------------


class VoiceHints(BaseModel):
    """Soft preferences used when auto-assigning a voice to a character."""

    gender: str | None = None
    age: str | None = None
    accent: str | None = None
    tone: str | None = None


class Character(BaseModel):
    id: str
    name: str
    description: str | None = None
    voice_hints: VoiceHints = Field(default_factory=VoiceHints)
    color: str = "white"

    def hint_text(self) -> str:
        parts = [
            self.name,
            self.description or "",
            self.voice_hints.gender or "",
            self.voice_hints.age or "",
            self.voice_hints.accent or "",
            self.voice_hints.tone or "",
        ]
        return " ".join(p for p in parts if p).lower()


class Line(BaseModel):
    id: str
    type: Literal["speech", "stage"] = "speech"
    character: str | None = None
    text: str
    direction: str | None = None
    pause_after: float = 0.4

    @model_validator(mode="after")
    def _check_character(self) -> "Line":
        if self.type == "speech" and not self.character:
            raise ValueError(f"line {self.id}: speech lines require a `character`")
        if self.type == "stage":
            self.character = None
        return self

    @property
    def is_spoken(self) -> bool:
        return self.type == "speech"


class Script(BaseModel):
    id: str
    title: str
    author: str | None = None
    characters: list[Character]
    lines: list[Line]

    @model_validator(mode="after")
    def _check_refs(self) -> "Script":
        ids = {c.id for c in self.characters}
        if len(ids) != len(self.characters):
            raise ValueError("duplicate character ids")
        line_ids = [ln.id for ln in self.lines]
        if len(set(line_ids)) != len(line_ids):
            raise ValueError("duplicate line ids")
        for ln in self.lines:
            if ln.character and ln.character not in ids:
                raise ValueError(f"line {ln.id}: unknown character {ln.character!r}")
        return self

    @classmethod
    def load(cls, path: str | Path) -> "Script":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls.model_validate(data)

    def character(self, cid: str) -> Character:
        for c in self.characters:
            if c.id == cid:
                return c
        raise KeyError(cid)

    @property
    def spoken_lines(self) -> list[Line]:
        return [ln for ln in self.lines if ln.is_spoken]


# --- voice mapping -----------------------------------------------------------


class VoiceSettings(BaseModel):
    stability: float = 0.45
    similarity_boost: float = 0.8
    style: float = 0.25
    use_speaker_boost: bool = True
    speed: float = 1.0


class Assignment(BaseModel):
    voice_id: str
    voice_name: str = ""
    settings: VoiceSettings = Field(default_factory=VoiceSettings)


class VoiceMap(BaseModel):
    """Editable mapping of character id -> ElevenLabs voice."""

    model_id: str = "eleven_multilingual_v2"
    output_format: str = "mp3_44100_128"
    assignments: dict[str, Assignment] = Field(default_factory=dict)

    @classmethod
    def load(cls, path: str | Path) -> "VoiceMap":
        return cls.model_validate(json.loads(Path(path).read_text(encoding="utf-8")))

    def save(self, path: str | Path) -> None:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(
            json.dumps(self.model_dump(), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )


# --- cache keys --------------------------------------------------------------


def slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-") or "untitled"


def render_key(line: Line, assignment: Assignment, model_id: str, fmt: str) -> str:
    """Stable hash over everything that affects the rendered audio.

    Changing a line's text, its voice, or its settings changes the key, so
    `generate` only re-synthesises what actually moved.
    """
    payload = json.dumps(
        {
            "text": line.text,
            "direction": line.direction,
            "voice_id": assignment.voice_id,
            "settings": assignment.settings.model_dump(),
            "model_id": model_id,
            "format": fmt,
        },
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]
