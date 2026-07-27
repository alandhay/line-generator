"""Export a generated performance to a web bundle the React autocue can play.

The bundle is deliberately host-agnostic: a `performance.json` timeline plus the
audio files it references. The standalone web app fetches it; a future MCP app
would hand the same structure to the component through the host callback.
"""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from pathlib import Path

from .models import Line, Script, slugify
from .tts import audio_dir, load_manifest

# How long a line with no audio (stage direction, or not-yet-generated) is held
# on screen. Scaled a little by length so long directions don't flash past.
STAGE_BASE = 1.4
SPEECH_FALLBACK_BASE = 1.2
PER_WORD = 0.28

# Rich colour names -> pleasant, theme-friendly hex. Anything not listed passes
# through verbatim (CSS understands `cyan`, `#abc`, etc.), falling back to a
# neutral in the component if the browser can't resolve it.
COLOR_MAP = {
    "cyan": "#5ec8d8",
    "magenta": "#d886c9",
    "green": "#7bc86c",
    "yellow": "#e2c56a",
    "red": "#e06c75",
    "blue": "#6c9ce0",
    "white": "#e6e6e6",
    "grey50": "#9aa0a6",
}


@dataclass
class ExportResult:
    performance_path: Path
    bundle_dir: Path
    segments: int
    with_audio: int


def _display_duration(line: Line) -> float:
    words = max(1, len(line.text.split()))
    base = STAGE_BASE if line.type == "stage" else SPEECH_FALLBACK_BASE
    return round(base + PER_WORD * words, 2)


def _probe_duration(path: Path) -> float | None:
    try:
        import soundfile as sf

        info = sf.info(str(path))
        return round(info.frames / float(info.samplerate), 3)
    except Exception:
        return None


def _color(script: Script, character_id: str | None) -> str:
    if not character_id:
        return COLOR_MAP["grey50"]
    try:
        name = script.character(character_id).color
    except KeyError:
        return COLOR_MAP["white"]
    return COLOR_MAP.get(name, name)


def build_performance(
    script: Script,
    audio_root: Path,
) -> tuple[dict, dict[str, Path]]:
    """Return (performance dict, {audio filename -> source path}).

    Every script line becomes a segment, in order. Speech lines that have been
    generated carry an `audio` filename and its measured `duration`; everything
    else carries only a `displayDuration` so the autocue still paces it.
    """
    manifest = load_manifest(audio_root, script)
    src_dir = audio_dir(audio_root, script)

    segments: list[dict] = []
    audio_sources: dict[str, Path] = {}

    for line in script.lines:
        seg: dict = {
            "lineId": line.id,
            "type": line.type,
            "text": line.text,
            "pauseAfter": max(0.0, line.pause_after),
        }
        if line.character:
            seg["characterId"] = line.character
            try:
                seg["speaker"] = script.character(line.character).name
            except KeyError:
                seg["speaker"] = line.character
        else:
            seg["speaker"] = None
        seg["color"] = _color(script, line.character)
        if line.direction:
            seg["direction"] = line.direction

        audio_file = manifest.get(line.id)
        src = (src_dir / audio_file) if audio_file else None
        duration = _probe_duration(src) if src and src.exists() else None

        if src and src.exists() and duration is not None:
            seg["audio"] = audio_file
            seg["duration"] = duration
            audio_sources[audio_file] = src
        else:
            seg["audio"] = None
            seg["displayDuration"] = _display_duration(line)

        segments.append(seg)

    performance = {
        "schema": "line-generator/performance@1",
        "id": script.id,
        "title": script.title,
        "author": script.author,
        "characters": [
            {"id": c.id, "name": c.name, "color": _color(script, c.id)}
            for c in script.characters
        ],
        "segments": segments,
    }
    return performance, audio_sources


def export_bundle(
    script: Script,
    audio_root: Path,
    web_public: Path,
) -> ExportResult:
    """Write performance.json + audio into web_public/performances/<id>/ and
    refresh the performances index the web app reads to populate its picker."""
    performance, audio_sources = build_performance(script, audio_root)

    bundle_dir = Path(web_public) / "performances" / slugify(script.id)
    bundle_dir.mkdir(parents=True, exist_ok=True)

    for name, src in audio_sources.items():
        dst = bundle_dir / name
        if not dst.exists() or dst.stat().st_mtime < src.stat().st_mtime:
            shutil.copy2(src, dst)

    # Drop audio that no longer belongs to this performance.
    keep = set(audio_sources) | {"performance.json"}
    for f in bundle_dir.iterdir():
        if f.is_file() and f.name not in keep:
            f.unlink()

    perf_path = bundle_dir / "performance.json"
    perf_path.write_text(
        json.dumps(performance, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    _write_index(Path(web_public), script)

    with_audio = sum(1 for s in performance["segments"] if s.get("audio"))
    return ExportResult(perf_path, bundle_dir, len(performance["segments"]), with_audio)


def _write_index(web_public: Path, script: Script) -> None:
    """Maintain performances/index.json listing every exported performance."""
    root = web_public / "performances"
    entries: dict[str, dict] = {}
    index_path = root / "index.json"
    if index_path.exists():
        try:
            for e in json.loads(index_path.read_text(encoding="utf-8")).get("performances", []):
                entries[e["id"]] = e
        except Exception:
            pass
    entries[slugify(script.id)] = {
        "id": slugify(script.id),
        "title": script.title,
        "author": script.author,
        "path": f"performances/{slugify(script.id)}/performance.json",
    }
    index_path.write_text(
        json.dumps({"performances": list(entries.values())}, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
