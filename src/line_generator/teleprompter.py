"""Rich teleprompter: shows the line being delivered as playback proceeds."""

from __future__ import annotations

import time
from pathlib import Path

from rich.align import Align
from rich.console import Console, Group
from rich.live import Live
from rich.panel import Panel
from rich.progress_bar import ProgressBar
from rich.table import Table
from rich.text import Text

from .models import Line, Script, VoiceMap
from .player import Player

CONTEXT_BEFORE = 3
CONTEXT_AFTER = 4

# Legacy Windows consoles are cp1252 and blow up on the nicer glyphs.
_CUE = "▶"
_RULE = "— end of scene —"


def _ascii_fallback(console: Console) -> bool:
    enc = getattr(console.file, "encoding", None) or "utf-8"
    try:
        _CUE.encode(enc)
        return False
    except (UnicodeEncodeError, LookupError):
        return True


def _color(script: Script, line: Line) -> str:
    if not line.character:
        return "grey50"
    try:
        return script.character(line.character).color
    except KeyError:
        return "white"


def _speaker(script: Script, line: Line) -> str:
    if not line.character:
        return "STAGE"
    try:
        return script.character(line.character).name.upper()
    except KeyError:
        return line.character


def _render_line(script: Script, line: Line, state: str) -> Text:
    """state: 'past' | 'current' | 'future'"""
    color = _color(script, line)
    if line.type == "stage":
        body = Text(f"  {line.text}", style="italic grey50" if state != "current" else "italic grey70")
        return body

    name = _speaker(script, line)
    if state == "current":
        t = Text()
        t.append(f"{name}\n", style=f"bold {color}")
        t.append(line.text, style="bold white")
        if line.direction:
            t.append(f"\n({line.direction})", style="italic grey62")
        return t

    dim = "grey35" if state == "future" else "grey27"
    t = Text()
    t.append(f"{name}: ", style=dim)
    t.append(line.text, style=dim)
    return t


def _frame(script: Script, index: int, progress: float, paused: bool, cue: str = _CUE) -> Panel:
    lines = script.lines
    start = max(0, index - CONTEXT_BEFORE)
    end = min(len(lines), index + CONTEXT_AFTER + 1)

    body = Table.grid(padding=(0, 1))
    body.add_column(width=2, no_wrap=True)
    body.add_column(ratio=1)

    for i in range(start, end):
        state = "current" if i == index else ("past" if i < index else "future")
        marker = Text(cue if state == "current" else " ", style="bold yellow")
        body.add_row(marker, _render_line(script, lines[i], state))
        body.add_row("", "")

    bar = ProgressBar(total=1.0, completed=progress, width=None, complete_style="yellow")
    footer = Table.grid(expand=True)
    footer.add_column(ratio=1)
    footer.add_column(justify="right", width=22)
    status = "PAUSED" if paused else "playing"
    footer.add_row(bar, Text(f" {index + 1}/{len(lines)}  {status}", style="grey58"))

    return Panel(
        Group(body, Text(""), footer),
        title=Text(script.title, style="bold"),
        subtitle=Text("space/ctrl-c to stop", style="grey42"),
        border_style="grey30",
        padding=(1, 2),
    )


def run(
    script: Script,
    vmap: VoiceMap,
    audio: dict[str, Path],
    console: Console | None = None,
    stage_dwell: float = 1.6,
    speed: float = 1.0,
) -> None:
    """Play the script through, keeping the display in step with the audio.

    `audio` maps line id -> rendered file. Lines with no audio (stage
    directions, or anything not yet generated) are held on screen instead.
    """
    console = console or Console()
    player = Player()
    cue = ">" if _ascii_fallback(console) else _CUE

    with Live(console=console, refresh_per_second=20, screen=True) as live:
        try:
            for index, line in enumerate(script.lines):
                path = audio.get(line.id)

                if path is None or not Path(path).exists():
                    dwell = stage_dwell if line.type == "stage" else 1.0
                    deadline = time.monotonic() + dwell
                    while time.monotonic() < deadline:
                        done = 1 - (deadline - time.monotonic()) / dwell
                        live.update(_frame(script, index, done, paused=False, cue=cue))
                        time.sleep(0.05)
                    continue

                playback = player.play(Path(path))
                while playback.is_playing():
                    live.update(_frame(script, index, playback.progress, paused=False, cue=cue))
                    time.sleep(0.05)
                live.update(_frame(script, index, 1.0, paused=False, cue=cue))

                pause = max(0.0, line.pause_after) / max(speed, 0.1)
                if pause:
                    time.sleep(pause)
        except KeyboardInterrupt:
            player.stop()
            live.update(Align.center(Text("stopped", style="bold red")))
            time.sleep(0.2)
            return

    console.print(f"[grey58]{_RULE if not _ascii_fallback(console) else '-- end of scene --'}[/]")
