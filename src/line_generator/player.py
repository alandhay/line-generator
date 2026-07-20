"""Non-blocking audio playback.

Prefers sounddevice (gives us a real progress read-out for the teleprompter) and
falls back to ffplay when the file or the audio device won't cooperate.
"""

from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path


class PlaybackError(RuntimeError):
    pass


class Playback:
    """A single clip in flight."""

    def __init__(self, duration: float):
        self.duration = duration
        self._started = time.monotonic()

    @property
    def elapsed(self) -> float:
        return time.monotonic() - self._started

    @property
    def progress(self) -> float:
        if self.duration <= 0:
            return 1.0
        return min(1.0, self.elapsed / self.duration)

    def is_playing(self) -> bool:
        return self.elapsed < self.duration

    def stop(self) -> None:  # pragma: no cover - overridden per backend
        pass


class _SdPlayback(Playback):
    """Duration is exact here (we decoded the file), so the clock is enough."""

    def __init__(self, duration: float, sd):
        super().__init__(duration)
        self._sd = sd

    def stop(self) -> None:
        try:
            self._sd.stop()
        except Exception:
            pass


class _ProcPlayback(Playback):
    def __init__(self, duration: float, proc: subprocess.Popen):
        super().__init__(duration)
        self._proc = proc

    def is_playing(self) -> bool:
        return self._proc.poll() is None

    def stop(self) -> None:
        if self._proc.poll() is None:
            self._proc.terminate()


class Player:
    """Backend-agnostic entry point: `play(path)` returns a live Playback."""

    def __init__(self, backend: str = "auto"):
        self.backend = backend
        self._sd = None
        self._sf = None
        if backend in ("auto", "sounddevice"):
            try:
                import sounddevice as sd
                import soundfile as sf

                self._sd, self._sf = sd, sf
            except Exception:
                if backend == "sounddevice":
                    raise
        if self._sd is None and not shutil.which("ffplay"):
            raise PlaybackError(
                "no playback backend: install sounddevice+soundfile, or put ffplay on PATH"
            )

    def play(self, path: Path) -> Playback:
        if self._sd is not None:
            try:
                data, sr = self._sf.read(str(path), dtype="float32", always_2d=True)
                self._sd.play(data, sr)
                return _SdPlayback(len(data) / float(sr), self._sd)
            except Exception:
                self._sd = None  # fall through to ffplay for the rest of the run
        return self._play_ffplay(path)

    def _play_ffplay(self, path: Path) -> Playback:
        if not shutil.which("ffplay"):
            raise PlaybackError("ffplay not found and sounddevice is unavailable")
        proc = subprocess.Popen(
            ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", str(path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return _ProcPlayback(probe_duration(path), proc)

    def stop(self) -> None:
        if self._sd is not None:
            try:
                self._sd.stop()
            except Exception:
                pass


def probe_duration(path: Path) -> float:
    """Best-effort clip length; only needed for the ffplay progress bar."""
    if shutil.which("ffprobe"):
        try:
            out = subprocess.run(
                [
                    "ffprobe", "-v", "quiet", "-show_entries", "format=duration",
                    "-of", "csv=p=0", str(path),
                ],
                capture_output=True, text=True, timeout=10,
            ).stdout.strip()
            return float(out)
        except Exception:
            pass
    return 0.0
