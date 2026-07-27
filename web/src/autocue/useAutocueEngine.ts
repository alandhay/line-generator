import { useCallback, useEffect, useRef, useState } from "react";
import type { Performance, Segment } from "../types";

export type ResolveAudioUrl = (fileName: string) => string;

interface EngineArgs {
  performance: Performance;
  audioRef: React.RefObject<HTMLAudioElement>;
  resolveAudioUrl: ResolveAudioUrl;
  /** Called every animation frame with the live playhead — drives the scroll. */
  onFrame: (index: number, progressWithinSegment: number) => void;
  autoPlay?: boolean;
}

interface Live {
  index: number;
  phase: "content" | "dwell";
  /** Seconds accrued in each phase; only advanced while playing. */
  tContent: number;
  tDwell: number;
  lastNow: number;
  audioStartedFor: number | null;
  playing: boolean;
  finished: boolean;
}

const clamp01 = (n: number) => (n < 0 ? 0 : n > 1 ? 1 : n);

/**
 * Owns the performance timeline. Voiced segments are paced by the real <audio>
 * element (exact, self-correcting); unvoiced segments and the pause after each
 * line are paced by accumulating frame deltas — which only accrue while playing,
 * so a pause freezes the playhead with no bookkeeping. One rAF loop runs the
 * machine and reports the playhead so the view glides without re-rendering.
 */
export function useAutocueEngine({
  performance,
  audioRef,
  resolveAudioUrl,
  onFrame,
  autoPlay = false,
}: EngineArgs) {
  const segments = performance.segments;

  const [index, setIndex] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [finished, setFinished] = useState(false);

  const live = useRef<Live>({
    index: 0,
    phase: "content",
    tContent: 0,
    tDwell: 0,
    lastNow: 0,
    audioStartedFor: null,
    playing: false,
    finished: false,
  });

  // Keep the latest closures reachable from the long-lived rAF loop.
  const onFrameRef = useRef(onFrame);
  onFrameRef.current = onFrame;
  const resolveRef = useRef(resolveAudioUrl);
  resolveRef.current = resolveAudioUrl;
  const segmentsRef = useRef(segments);
  segmentsRef.current = segments;

  const durationOf = useCallback((seg: Segment): number => {
    const el = audioRef.current;
    if (seg.audio && el && Number.isFinite(el.duration) && el.duration > 0) {
      return el.duration;
    }
    if (seg.audio && seg.duration) return seg.duration;
    return seg.displayDuration ?? 1.2;
  }, [audioRef]);

  const loadAudio = useCallback((seg: Segment) => {
    const el = audioRef.current;
    if (!el) return;
    if (seg.audio) {
      el.src = resolveRef.current(seg.audio);
      el.currentTime = 0;
    } else {
      el.removeAttribute("src");
    }
  }, [audioRef]);

  const startSegment = useCallback((i: number) => {
    const L = live.current;
    L.index = i;
    L.phase = "content";
    L.tContent = 0;
    L.tDwell = 0;
    L.audioStartedFor = null;
    setIndex(i);
    loadAudio(segmentsRef.current[i]);
  }, [loadAudio]);

  const play = useCallback(() => {
    const L = live.current;
    if (L.finished) {
      L.finished = false;
      setFinished(false);
      startSegment(0);
    }
    L.playing = true;
    setPlaying(true);
    // Resume a clip already loaded for the current segment; a fresh one is
    // started lazily by the loop.
    const seg = segmentsRef.current[L.index];
    if (seg?.audio && L.audioStartedFor === L.index) {
      void audioRef.current?.play().catch(() => {});
    }
  }, [audioRef, startSegment]);

  const pause = useCallback(() => {
    live.current.playing = false;
    setPlaying(false);
    audioRef.current?.pause();
  }, [audioRef]);

  const toggle = useCallback(() => {
    (live.current.playing ? pause : play)();
  }, [play, pause]);

  const restart = useCallback(() => {
    startSegment(0);
    live.current.finished = false;
    live.current.playing = true;
    setFinished(false);
    setPlaying(true);
  }, [startSegment]);

  const seekToIndex = useCallback((i: number) => {
    const target = Math.max(0, Math.min(i, segmentsRef.current.length - 1));
    const wasPlaying = live.current.playing;
    startSegment(target);
    live.current.playing = wasPlaying;
    if (!wasPlaying) audioRef.current?.pause();
  }, [startSegment, audioRef]);

  // The loop.
  useEffect(() => {
    let raf = 0;
    const step = () => {
      raf = requestAnimationFrame(step);
      const L = live.current;
      const segs = segmentsRef.current;
      const seg = segs[L.index];
      if (!seg) return;

      const now = perfNow();
      let dt = (now - L.lastNow) / 1000;
      L.lastNow = now;
      if (!(dt > 0) || dt > 0.5) dt = 0; // first frame / tab-switch guard

      const el = audioRef.current;
      let progress = 0;

      if (L.phase === "content") {
        if (seg.audio && el) {
          // Lazily start the clip once we're actually playing this segment.
          if (L.playing && L.audioStartedFor !== L.index) {
            if (el.src !== resolveRef.current(seg.audio)) loadAudio(seg);
            L.audioStartedFor = L.index;
            void el.play().catch(() => {});
          }
          const dur = durationOf(seg);
          progress = clamp01(el.currentTime / dur);
          if (L.playing && (el.ended || el.currentTime >= dur - 0.03)) {
            L.phase = "dwell";
            L.tDwell = 0;
            progress = 1;
          }
        } else {
          if (L.playing) L.tContent += dt;
          const dur = durationOf(seg);
          progress = clamp01(L.tContent / dur);
          if (L.playing && L.tContent >= dur) {
            L.phase = "dwell";
            L.tDwell = 0;
            progress = 1;
          }
        }
      } else {
        progress = 1;
        if (L.playing) {
          L.tDwell += dt;
          if (L.tDwell >= (seg.pauseAfter ?? 0)) {
            const next = L.index + 1;
            if (next >= segs.length) {
              L.finished = true;
              L.playing = false;
              setFinished(true);
              setPlaying(false);
            } else {
              startSegment(next);
            }
          }
        }
      }

      onFrameRef.current(L.index, progress);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [audioRef, durationOf, loadAudio, startSegment]);

  // Advance out of a voiced segment the instant its clip actually ends.
  useEffect(() => {
    const el = audioRef.current;
    if (!el) return;
    const onEnded = () => {
      const L = live.current;
      if (L.phase === "content") {
        L.phase = "dwell";
        L.tDwell = 0;
      }
    };
    el.addEventListener("ended", onEnded);
    return () => el.removeEventListener("ended", onEnded);
  }, [audioRef]);

  // Prime the first segment; optionally roll straight into playback.
  useEffect(() => {
    startSegment(0);
    if (autoPlay) play();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [performance.id]);

  return { index, playing, finished, play, pause, toggle, restart, seekToIndex };
}

// performance.now is always available in the browser; wrapped for one call site.
function perfNow(): number {
  return performance.now();
}
