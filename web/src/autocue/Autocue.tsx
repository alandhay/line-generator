import { useCallback, useEffect, useLayoutEffect, useRef } from "react";
import type { Performance } from "../types";
import { useAutocueEngine, type ResolveAudioUrl } from "./useAutocueEngine";
import { anchorToTranslate, distanceOpacity, lerp, readAnchor, type Layout } from "./scroll";
import "./autocue.css";

export interface AutocueProps {
  performance: Performance;
  /** Map a bundle audio filename to a playable URL. */
  resolveAudioUrl: ResolveAudioUrl;
  autoPlay?: boolean;
  /** Fraction of viewport height where the reading line sits. */
  readingLine?: number;
  /** Render our own transport controls. Off when a host provides them. */
  showControls?: boolean;
}

/**
 * Host-agnostic autocue. Give it a performance and a way to resolve audio URLs;
 * it renders the scrolling script and keeps it glued to playback. It knows
 * nothing about where the data came from — a fetch, or an MCP tool result.
 */
export function Autocue({
  performance,
  resolveAudioUrl,
  autoPlay = false,
  readingLine = 0.4,
  showControls = true,
}: AutocueProps) {
  const viewportRef = useRef<HTMLDivElement>(null);
  const columnRef = useRef<HTMLDivElement>(null);
  const audioRef = useRef<HTMLAudioElement>(null);
  const segRefs = useRef<(HTMLDivElement | null)[]>([]);

  const layout = useRef<Layout>({ tops: [], heights: [] });
  const translate = useRef(0);
  const readingY = useRef(0);

  const measure = useCallback(() => {
    const vp = viewportRef.current;
    const col = columnRef.current;
    if (!vp || !col) return;
    readingY.current = vp.clientHeight * readingLine;
    const base = col.getBoundingClientRect().top;
    const tops: number[] = [];
    const heights: number[] = [];
    segRefs.current.forEach((el) => {
      if (!el) {
        tops.push(0);
        heights.push(0);
        return;
      }
      const r = el.getBoundingClientRect();
      tops.push(r.top - base);
      heights.push(r.height);
    });
    layout.current = { tops, heights };
  }, [readingLine]);

  useLayoutEffect(() => {
    segRefs.current.length = performance.segments.length;
    measure();
    const ro = new ResizeObserver(measure);
    if (viewportRef.current) ro.observe(viewportRef.current);
    if (columnRef.current) ro.observe(columnRef.current);
    window.addEventListener("resize", measure);
    return () => {
      ro.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, [measure, performance.id]);

  // The per-frame paint: glide the column and fade lines by distance. Runs
  // outside React's render cycle for smoothness — we mutate style directly.
  const onFrame = useCallback((index: number, progress: number) => {
    const col = columnRef.current;
    if (!col) return;
    const target = anchorToTranslate(
      readAnchor(layout.current, index, progress),
      readingY.current,
    );
    translate.current = lerp(translate.current, target, 0.16);
    col.style.transform = `translate3d(0, ${translate.current.toFixed(2)}px, 0)`;

    const fade = (viewportRef.current?.clientHeight ?? 600) * 0.55;
    const { tops, heights } = layout.current;
    segRefs.current.forEach((el, i) => {
      if (!el) return;
      const centre = tops[i] + heights[i] / 2 + translate.current;
      const dist = centre - readingY.current;
      el.style.opacity = distanceOpacity(dist, fade).toFixed(3);
      el.classList.toggle("is-active", i === index);
    });
  }, []);

  const engine = useAutocueEngine({
    performance,
    audioRef,
    resolveAudioUrl,
    onFrame,
    autoPlay,
  });

  // Space toggles play/pause, like a real autocue foot-pedal.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.code === "Space") {
        e.preventDefault();
        engine.toggle();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [engine]);

  return (
    <div className="autocue">
      <div className="autocue__viewport" ref={viewportRef}>
        <div className="autocue__readingline" style={{ top: `${readingLine * 100}%` }} />
        <div className="autocue__fade autocue__fade--top" />
        <div className="autocue__fade autocue__fade--bottom" />
        <div className="autocue__column" ref={columnRef}>
          {performance.segments.map((seg, i) => (
            <div
              key={seg.lineId}
              ref={(el) => {
                if (el) segRefs.current[i] = el;
              }}
              className={`autocue__seg autocue__seg--${seg.type}`}
              onClick={() => engine.seekToIndex(i)}
              style={{ ["--seg-color" as string]: seg.color }}
            >
              {seg.type === "stage" ? (
                <p className="autocue__stage">{seg.text}</p>
              ) : (
                <>
                  <div className="autocue__speaker">{seg.speaker}</div>
                  <p className="autocue__text">{seg.text}</p>
                  {seg.direction && <p className="autocue__direction">({seg.direction})</p>}
                </>
              )}
            </div>
          ))}
          <div className="autocue__tail" />
        </div>
      </div>

      <audio ref={audioRef} preload="auto" />

      {showControls && (
        <div className="autocue__controls">
          <button className="autocue__btn" onClick={engine.toggle}>
            {engine.playing ? "❚❚ Pause" : "▶ Play"}
          </button>
          <button className="autocue__btn autocue__btn--ghost" onClick={engine.restart}>
            ↻ Restart
          </button>
          <span className="autocue__counter">
            {engine.index + 1} / {performance.segments.length}
            {engine.finished ? " · end" : ""}
          </span>
        </div>
      )}
    </div>
  );
}
