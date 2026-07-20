"""Render script lines to audio files via the ElevenLabs API, with caching."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from .models import Line, Script, VoiceMap, render_key, slugify

MANIFEST_NAME = "manifest.json"


@dataclass
class RenderedLine:
    line_id: str
    path: Path
    cached: bool


def audio_dir(root: Path, script: Script) -> Path:
    return Path(root) / slugify(script.id or script.title)


def manifest_path(root: Path, script: Script) -> Path:
    return audio_dir(root, script) / MANIFEST_NAME


def load_manifest(root: Path, script: Script) -> dict[str, str]:
    """line_id -> audio filename, for whatever was rendered last time."""
    p = manifest_path(root, script)
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding="utf-8")).get("lines", {})


def _ext(fmt: str) -> str:
    return "wav" if fmt.startswith("pcm") else "mp3"


def synth_line(client, line: Line, vmap: VoiceMap, out_path: Path) -> None:
    assignment = vmap.assignments[line.character]
    s = assignment.settings
    stream = client.text_to_speech.convert(
        voice_id=assignment.voice_id,
        model_id=vmap.model_id,
        output_format=vmap.output_format,
        text=line.text,
        voice_settings={
            "stability": s.stability,
            "similarity_boost": s.similarity_boost,
            "style": s.style,
            "use_speaker_boost": s.use_speaker_boost,
            "speed": s.speed,
        },
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "wb") as fh:
        for chunk in stream:
            if chunk:
                fh.write(chunk)


def generate(
    client,
    script: Script,
    vmap: VoiceMap,
    root: Path,
    force: bool = False,
    on_line=None,
) -> list[RenderedLine]:
    """Render every spoken line; skip any whose cache key is unchanged."""
    missing = [c.id for c in script.characters if c.id not in vmap.assignments]
    if missing:
        raise RuntimeError(f"no voice assigned for: {', '.join(missing)} — run `assign` first")

    out_dir = audio_dir(root, script)
    out_dir.mkdir(parents=True, exist_ok=True)
    ext = _ext(vmap.output_format)

    results: list[RenderedLine] = []
    manifest: dict[str, str] = {}

    for line in script.spoken_lines:
        assignment = vmap.assignments[line.character]
        key = render_key(line, assignment, vmap.model_id, vmap.output_format)
        path = out_dir / f"{line.id}__{key}.{ext}"
        cached = path.exists() and not force
        if not cached:
            synth_line(client, line, vmap, path)
        manifest[line.id] = path.name
        rendered = RenderedLine(line_id=line.id, path=path, cached=cached)
        results.append(rendered)
        if on_line:
            on_line(line, rendered)

    manifest_path(root, script).write_text(
        json.dumps({"script": script.id, "lines": manifest}, indent=2) + "\n",
        encoding="utf-8",
    )
    _prune(out_dir, set(manifest.values()), ext)
    return results


def _prune(out_dir: Path, keep: set[str], ext: str) -> None:
    """Drop stale renders left behind by edited lines."""
    for f in out_dir.glob(f"*.{ext}"):
        if f.name not in keep:
            f.unlink(missing_ok=True)
