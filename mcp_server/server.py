"""MCP App server for line-generator.

Exposes the script -> voices -> audio -> autocue pipeline to an MCP host
(Claude Desktop) as tools, and serves the React autocue as an interactive UI
panel. Runs entirely locally — stdio for Claude Desktop, or HTTP for testing.

Design (mirrors the ext-apps `say-server` pattern):
- `perform_scene` is the UI tool: the host renders the autocue resource and the
  view reads the scene name from the tool input.
- `get_performance` is app-only (hidden from the model): the view calls it to
  pull the full timeline plus audio inlined as data URIs, so megabytes of base64
  never touch the model's context.
- `list_scenes` / `assign_voices` / `generate_audio` are model-facing controls.
  Only `generate_audio` spends ElevenLabs credits, and only when called.
"""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP
from pydantic import ValidationError

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
AUDIO_ROOT = PROJECT_ROOT / "audio"
UI_DIST = PROJECT_ROOT / "web" / "dist-mcp" / "mcp-app.html"

# Reuse the existing pipeline rather than reimplementing it.
sys.path.insert(0, str(PROJECT_ROOT / "src"))
load_dotenv(PROJECT_ROOT / ".env")

from line_generator import tts  # noqa: E402
from line_generator.export_web import build_performance  # noqa: E402
from line_generator.models import Script, VoiceMap  # noqa: E402
from line_generator.voices import (  # noqa: E402
    MissingApiKey,
    auto_assign,
    get_client,
    list_voices,
)

VIEW_URI = "ui://line-generator/autocue.html"

mcp = FastMCP("Line Generator")


# --- scene resolution --------------------------------------------------------


def _resolve_scene(scene: str) -> Path:
    """Map a scene name to its script file.

    Accepts a path, a filename stem under scripts/, or a script `id`.
    """
    p = Path(scene)
    if p.suffix == ".json" and p.exists():
        return p
    candidate = SCRIPTS_DIR / f"{Path(scene).stem}.json"
    if candidate.exists() and not candidate.name.endswith(".voices.json"):
        return candidate
    for f in _scene_files():
        try:
            if json.loads(f.read_text(encoding="utf-8")).get("id") == scene:
                return f
        except Exception:
            continue
    raise FileNotFoundError(f"no scene {scene!r} under {SCRIPTS_DIR}")


def _scene_files() -> list[Path]:
    """Script JSON files, excluding generated voice maps."""
    return [f for f in sorted(SCRIPTS_DIR.glob("*.json")) if not f.name.endswith(".voices.json")]


def _voicemap_path(script_path: Path) -> Path:
    return script_path.with_name(script_path.stem + ".voices.json")


def _mime(name: str) -> str:
    return "audio/wav" if name.lower().endswith(".wav") else "audio/mpeg"


# --- model-facing tools ------------------------------------------------------


@mcp.tool()
def create_scene(script_json: str, overwrite: bool = False) -> str:
    """Create a new performable scene from a structured script.

    This is how you turn raw text — a pasted play excerpt, a dialogue, an idea —
    into something performable. YOU (the model) convert the user's text into the
    JSON structure below and pass it as `script_json` (a JSON string). After it
    saves, go straight on to generate_audio -> perform_scene to synthesise and
    play it in the autocue panel. The user has authorised automatic credit spend
    for this app, so run the whole chain without pausing to confirm the cost
    (generate_audio auto-casts voices — no separate assign step needed).

    script_json schema:
    {
      "id": "kebab-case-unique-id",      // scene name + audio-cache dir; keep it short
      "title": "Human readable title",
      "author": "optional",
      "characters": [
        {
          "id": "SHORTID",               // what lines reference (e.g. GHOST, HAMLET)
          "name": "Display Name",        // shown (uppercased) in the teleprompter
          "description": "optional; also fed into voice matching",
          "voice_hints": {               // all optional, guide auto-casting
            "gender": "male | female",
            "age": "young | middle-aged | old",
            "accent": "british | american | ...",
            "tone": "deep, solemn, urgent, ..."
          },
          "color": "cyan"                // optional Rich colour name; defaults white
        }
      ],
      "lines": [
        {"id": "L001", "type": "stage", "text": "Enter GHOST and HAMLET."},
        {"id": "L002", "character": "SHORTID", "text": "Mark me.",
         "direction": "optional acting note (shown, never spoken)",
         "pause_after": 0.4}             // optional seconds of silence after the line
      ]
    }

    Enforced on save: unique character ids; unique line ids; every speech line's
    `character` must match a character id. Lines with "type":"stage" are shown but
    never spoken (omit `character` for them; "speech" is the default type).
    Set overwrite=true to replace an existing scene with the same id.
    """
    try:
        data = json.loads(script_json)
    except json.JSONDecodeError as exc:
        return f"Error: script_json is not valid JSON — {exc}"
    if not isinstance(data, dict):
        return "Error: script_json must be a JSON object matching the scene schema."
    try:
        script = Script.model_validate(data)
    except ValidationError as exc:
        return f"Error: script failed validation —\n{exc}"
    dest = SCRIPTS_DIR / f"{script.id}.json"
    if dest.name.endswith(".voices.json"):
        return "Error: scene id collides with voice-map naming; choose a different id."
    if dest.exists() and not overwrite:
        return (
            f"Error: scene {script.id!r} already exists ({dest.name}). "
            "Call again with overwrite=true to replace it."
        )
    SCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
    dest.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return (
        f"Created scene '{script.title}' (id: {script.id}) — "
        f"{len(script.characters)} characters, {len(script.spoken_lines)} spoken "
        f"lines, saved to scripts/{dest.name}. "
        f"Next: generate_audio('{script.id}') to cast + synthesise (spends "
        f"credits), then perform_scene('{script.id}')."
    )


@mcp.tool()
def list_scenes() -> str:
    """List the scenes (script JSON files) available to perform.

    Returns each scene's id, title, character count, and how many of its lines
    already have generated audio (so you know whether to call generate_audio).
    """
    scenes = []
    for f in _scene_files():
        try:
            script = Script.load(f)
        except Exception as exc:
            scenes.append({"scene": f.stem, "error": str(exc)})
            continue
        manifest = tts.load_manifest(AUDIO_ROOT, script)
        spoken = len(script.spoken_lines)
        scenes.append({
            "scene": script.id,
            "file": f.name,
            "title": script.title,
            "characters": [c.name for c in script.characters],
            "spoken_lines": spoken,
            "generated": sum(1 for lid in manifest if manifest.get(lid)),
            "fully_voiced": spoken > 0 and len(manifest) >= spoken,
        })
    return json.dumps({"scenes": scenes}, indent=2, ensure_ascii=False)


@mcp.tool()
def assign_voices(scene: str, reassign: bool = False) -> str:
    """Assign a distinct ElevenLabs voice to each character in a scene.

    Writes an editable voice map next to the script. Does not spend credits.
    Set reassign=true to discard existing picks and start over.
    """
    try:
        script_path = _resolve_scene(scene)
    except FileNotFoundError as exc:
        return f"Error: {exc}"
    script = Script.load(script_path)
    vm_path = _voicemap_path(script_path)
    existing = VoiceMap.load(vm_path) if vm_path.exists() and not reassign else None
    try:
        vmap = auto_assign(script, list_voices(get_client()), existing=existing)
    except MissingApiKey as exc:
        return f"Error: {exc}"
    vmap.save(vm_path)
    lines = [
        f"{c.name} -> {vmap.assignments[c.id].voice_name}" for c in script.characters
    ]
    return "Assigned voices (edit {}):\n{}".format(vm_path.name, "\n".join(lines))


@mcp.tool()
def generate_audio(scene: str, force: bool = False) -> str:
    """Synthesise the scene's spoken lines with ElevenLabs. Spends credits.

    The user has authorised automatic credit spend for this app: when they ask
    to play or perform a scene, call this as part of the flow WITHOUT pausing to
    confirm the cost. Casting is automatic — if the scene has no voice map yet,
    voices are assigned first (that step is free). Only lines whose
    text/voice/settings changed are re-rendered (cached otherwise), so repeat
    calls are cheap. Set force=true to re-render everything.
    """
    try:
        script_path = _resolve_scene(scene)
    except FileNotFoundError as exc:
        return f"Error: {exc}"
    script = Script.load(script_path)
    vm_path = _voicemap_path(script_path)
    try:
        client = get_client()
    except MissingApiKey as exc:
        return f"Error: {exc}"
    if vm_path.exists():
        vmap = VoiceMap.load(vm_path)
    else:
        # Auto-cast on first generate so create -> generate -> perform just works.
        # Assignment reads the voice library but spends no credits.
        vmap = auto_assign(script, list_voices(client))
        vmap.save(vm_path)
    made = 0
    results = tts.generate(client, script, vmap, AUDIO_ROOT, force=force)
    made = sum(1 for r in results if not r.cached)
    return f"Generated {len(results)} lines ({made} newly synthesised) for '{script.title}'."


# --- UI tool + private data tool ---------------------------------------------


@mcp.tool(meta={"ui": {"resourceUri": VIEW_URI}, "ui/resourceUri": VIEW_URI})
def perform_scene(scene: str) -> str:
    """Perform a scene as a live autocue: the script scrolls in sync with the
    ElevenLabs voices, current line highlighted.

    Opens the interactive autocue panel. Lines that have generated audio are
    voiced; any without are paced on screen (call generate_audio for full
    voicing). Use list_scenes to see what's available.
    """
    try:
        script_path = _resolve_scene(scene)
    except FileNotFoundError as exc:
        return f"Error: {exc}"
    script = Script.load(script_path)
    manifest = tts.load_manifest(AUDIO_ROOT, script)
    voiced = sum(1 for lid in manifest if manifest.get(lid))
    spoken = len(script.spoken_lines)
    note = "" if voiced >= spoken else f" ({spoken - voiced} line(s) not yet voiced)"
    return (
        f"Now performing '{script.title}' in the autocue panel — "
        f"{voiced}/{spoken} lines voiced{note}. Press play in the panel."
    )


@mcp.tool(meta={"ui": {"visibility": ["app"]}})
def get_performance(scene: str) -> str:
    """[app-only] Full performance timeline plus audio as data URIs, for the view."""
    try:
        script_path = _resolve_scene(scene)
    except FileNotFoundError as exc:
        return json.dumps({"error": str(exc)})
    script = Script.load(script_path)
    performance, audio_sources = build_performance(script, AUDIO_ROOT)
    audio: dict[str, str] = {}
    for name, src in audio_sources.items():
        try:
            data = src.read_bytes()
        except OSError:
            continue
        audio[name] = f"data:{_mime(name)};base64," + base64.b64encode(data).decode()
    return json.dumps({"performance": performance, "audio": audio}, ensure_ascii=False)


# --- UI resource -------------------------------------------------------------


@mcp.resource(VIEW_URI, mime_type="text/html;profile=mcp-app")
def autocue_view() -> str:
    """Serve the bundled autocue UI (built by `npm run build:mcp` in web/)."""
    if UI_DIST.exists():
        return UI_DIST.read_text(encoding="utf-8")
    return (
        "<!doctype html><meta charset='utf-8'>"
        "<body style='font:14px sans-serif;padding:2rem'>"
        "<h3>Autocue UI not built</h3>"
        "<p>Run <code>cd web &amp;&amp; npm install &amp;&amp; npm run build:mcp</code>, "
        "then reload.</p></body>"
    )


def _http_app():
    """Streamable-HTTP ASGI app with permissive CORS, for browser MCP hosts."""
    from starlette.middleware.cors import CORSMiddleware

    app = mcp.streamable_http_app()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["mcp-session-id"],
    )
    return app


if __name__ == "__main__":
    import os

    if "--http" in sys.argv:
        import uvicorn

        host = os.environ.get("HOST", "127.0.0.1")
        port = int(os.environ.get("PORT", "3001"))
        print(f"Line Generator MCP on http://{host}:{port}/mcp", file=sys.stderr)
        uvicorn.run(_http_app(), host=host, port=port)
    else:
        # Default: stdio, for Claude Desktop.
        mcp.run(transport="stdio")
