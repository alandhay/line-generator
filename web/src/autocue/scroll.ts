// Pure geometry for the continuous glide. No React, no DOM — unit-testable.

export interface Layout {
  /** Top offset of each segment within the scrolling column, in px. */
  tops: number[];
  /** Rendered height of each segment, in px. */
  heights: number[];
}

/**
 * The y-coordinate (within the column) of the point currently being "read".
 * As `progress` runs 0→1 through a segment, the anchor travels from the top of
 * that segment to the top of the next, so the glide is continuous across
 * boundaries with no jump.
 */
export function readAnchor(layout: Layout, index: number, progress: number): number {
  const { tops, heights } = layout;
  if (tops.length === 0) return 0;
  const i = Math.max(0, Math.min(index, tops.length - 1));
  const p = Math.max(0, Math.min(progress, 1));
  return tops[i] + p * heights[i];
}

/**
 * translateY to apply to the column so the read anchor sits on the reading line.
 * Negative values scroll the text upward.
 */
export function anchorToTranslate(anchorY: number, readingLineY: number): number {
  return readingLineY - anchorY;
}

/** Move `current` a fraction of the way toward `target` — frame-rate glide smoothing. */
export function lerp(current: number, target: number, factor: number): number {
  return current + (target - current) * factor;
}

/**
 * Opacity for a segment whose centre is `distancePx` from the reading line.
 * Lines near the line are bright; distant ones fade toward `floor`.
 */
export function distanceOpacity(distancePx: number, fadePx: number, floor = 0.14): number {
  const t = 1 - Math.abs(distancePx) / fadePx;
  return Math.max(floor, Math.min(1, t));
}
