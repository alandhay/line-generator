"""CLI: load a script, assign voices, generate audio, play it back."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

# Keep Rich's box-drawing and arrows alive even when stdout is a cp1252 pipe.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    except Exception:
        pass

import typer
from rich.console import Console
from rich.table import Table

from . import tts
from .export_web import export_bundle
from .models import Script, VoiceMap
from .teleprompter import run as run_teleprompter
from .voices import MissingApiKey, auto_assign, get_client, list_voices

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="Turn a JSON script into a multi-voice ElevenLabs performance.",
)
console = Console()

DEFAULT_AUDIO_ROOT = Path("audio")
DEFAULT_WEB_PUBLIC = Path("web") / "public"


def _client():
    try:
        return get_client()
    except MissingApiKey as exc:
        console.print(f"[bold red]{exc}[/]")
        raise typer.Exit(1)


def _load_script(path: Path) -> Script:
    try:
        return Script.load(path)
    except Exception as exc:
        console.print(f"[bold red]could not load {path}:[/] {exc}")
        raise typer.Exit(1)


def _voicemap_path(script_path: Path, explicit: Optional[Path]) -> Path:
    return explicit or script_path.with_suffix(".voices.json")


def _load_voicemap(path: Path) -> VoiceMap:
    if not path.exists():
        console.print(f"[bold red]no voice map at {path}[/] — run `assign` first")
        raise typer.Exit(1)
    return VoiceMap.load(path)


@app.command()
def validate(script_path: Path = typer.Argument(..., help="Path to the script JSON")):
    """Check a script file parses and its references line up."""
    script = _load_script(script_path)
    spoken = len(script.spoken_lines)
    console.print(f"[green]OK[/] {script.title}")
    console.print(
        f"  {len(script.characters)} characters, {len(script.lines)} lines "
        f"({spoken} spoken, {len(script.lines) - spoken} stage)"
    )


@app.command("voices")
def voices_cmd(search: Optional[str] = typer.Option(None, help="Filter by substring")):
    """List the voices available in your ElevenLabs library."""
    infos = list_voices(_client())
    if search:
        infos = [v for v in infos if search.lower() in v.haystack]
    table = Table(title="ElevenLabs voices", header_style="bold")
    table.add_column("name")
    table.add_column("voice_id", style="grey58")
    table.add_column("labels", style="grey70")
    for v in infos:
        table.add_row(v.name, v.voice_id, ", ".join(f"{k}={x}" for k, x in v.labels.items()))
    console.print(table)


@app.command()
def assign(
    script_path: Path = typer.Argument(...),
    out: Optional[Path] = typer.Option(None, "--out", "-o", help="Voice map path"),
    reassign: bool = typer.Option(False, "--reassign", help="Discard existing assignments"),
):
    """Give each unique character a distinct voice; writes an editable voice map."""
    script = _load_script(script_path)
    path = _voicemap_path(script_path, out)
    existing = VoiceMap.load(path) if path.exists() and not reassign else None

    vmap = auto_assign(script, list_voices(_client()), existing=existing)
    vmap.save(path)

    table = Table(title=f"voice map → {path}", header_style="bold")
    table.add_column("character")
    table.add_column("voice")
    table.add_column("voice_id", style="grey58")
    table.add_column("stab/style/speed", style="grey70")
    for c in script.characters:
        a = vmap.assignments[c.id]
        s = a.settings
        table.add_row(
            f"[{c.color}]{c.name}[/]",
            a.voice_name,
            a.voice_id,
            f"{s.stability:.2f} / {s.style:.2f} / {s.speed:.2f}",
        )
    console.print(table)
    console.print("[grey58]Edit that file to override any pick, then run `generate`.[/]")


@app.command()
def generate(
    script_path: Path = typer.Argument(...),
    voice_map: Optional[Path] = typer.Option(None, "--voice-map", "-m"),
    audio_root: Path = typer.Option(DEFAULT_AUDIO_ROOT, "--audio-root"),
    force: bool = typer.Option(False, "--force", help="Re-synthesise even if cached"),
):
    """Synthesise every spoken line. Unchanged lines are reused from cache."""
    script = _load_script(script_path)
    vmap = _load_voicemap(_voicemap_path(script_path, voice_map))
    client = _client()

    made = 0

    def on_line(line, rendered):
        nonlocal made
        tag = "[grey42]cached[/]" if rendered.cached else "[green]rendered[/]"
        if not rendered.cached:
            made += 1
        console.print(f"  {tag} {line.id} [{'grey58'}]{line.text[:56]}…[/]")

    with console.status("synthesising…"):
        results = tts.generate(client, script, vmap, audio_root, force=force, on_line=on_line)
    console.print(
        f"[bold green]done[/] {len(results)} lines ({made} new) → "
        f"{tts.audio_dir(audio_root, script)}"
    )


@app.command()
def play(
    script_path: Path = typer.Argument(...),
    voice_map: Optional[Path] = typer.Option(None, "--voice-map", "-m"),
    audio_root: Path = typer.Option(DEFAULT_AUDIO_ROOT, "--audio-root"),
):
    """Play the generated performance with a live teleprompter."""
    script = _load_script(script_path)
    vmap = _load_voicemap(_voicemap_path(script_path, voice_map))

    manifest = tts.load_manifest(audio_root, script)
    if not manifest:
        console.print("[bold red]nothing generated yet[/] — run `generate` first")
        raise typer.Exit(1)

    directory = tts.audio_dir(audio_root, script)
    audio = {lid: directory / name for lid, name in manifest.items()}
    missing = [lid for lid, p in audio.items() if not p.exists()]
    if missing:
        console.print(f"[yellow]warning:[/] {len(missing)} lines have no audio; they'll be skipped")

    run_teleprompter(script, vmap, audio, console=console)


@app.command("export")
def export_cmd(
    script_path: Path = typer.Argument(...),
    audio_root: Path = typer.Option(DEFAULT_AUDIO_ROOT, "--audio-root"),
    web_public: Path = typer.Option(DEFAULT_WEB_PUBLIC, "--web-public"),
):
    """Write a web bundle (performance.json + audio) for the React autocue.

    Reads whatever `generate` has already produced; lines without audio are
    exported as timed segments so the autocue still paces them.
    """
    script = _load_script(script_path)
    result = export_bundle(script, audio_root, web_public)
    console.print(
        f"[bold green]exported[/] {result.segments} segments "
        f"({result.with_audio} with audio) → {result.performance_path}"
    )
    if result.with_audio < result.segments:
        gap = result.segments - result.with_audio
        console.print(
            f"[yellow]note:[/] {gap} segment(s) have no audio and will be timed on screen. "
            "Run `generate` first for full voicing."
        )
    console.print("[grey58]Then: cd web && npm install && npm run dev[/]")


@app.command()
def run(
    script_path: Path = typer.Argument(...),
    voice_map: Optional[Path] = typer.Option(None, "--voice-map", "-m"),
    audio_root: Path = typer.Option(DEFAULT_AUDIO_ROOT, "--audio-root"),
):
    """assign (if needed) → generate → play, in one go."""
    path = _voicemap_path(script_path, voice_map)
    if not path.exists():
        assign(script_path, out=path, reassign=False)
    generate(script_path, voice_map=path, audio_root=audio_root, force=False)
    play(script_path, voice_map=path, audio_root=audio_root)


if __name__ == "__main__":
    app()
