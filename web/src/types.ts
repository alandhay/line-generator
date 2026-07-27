// Mirror of the Python `export_web` schema (line-generator/performance@1).
// This is the single contract between the generator and the autocue component;
// keep it in step with src/line_generator/export_web.py.

export interface PerformanceCharacter {
  id: string;
  name: string;
  color: string;
}

export interface Segment {
  lineId: string;
  type: "speech" | "stage";
  speaker: string | null;
  characterId?: string;
  color: string;
  text: string;
  direction?: string;
  /** Filename within the performance bundle, or null when not voiced. */
  audio: string | null;
  /** Measured clip length in seconds; present only when `audio` is set. */
  duration?: number;
  /** On-screen dwell for unvoiced segments, in seconds. */
  displayDuration?: number;
  /** Silence held after the segment before advancing, in seconds. */
  pauseAfter: number;
}

export interface Performance {
  schema: string;
  id: string;
  title: string;
  author: string | null;
  characters: PerformanceCharacter[];
  segments: Segment[];
}

export interface PerformanceIndexEntry {
  id: string;
  title: string;
  author: string | null;
  path: string;
}

/** The effective duration the autocue paces a segment over. */
export function segmentSeconds(seg: Segment): number {
  if (seg.audio && seg.duration) return seg.duration;
  return seg.displayDuration ?? 1.2;
}
