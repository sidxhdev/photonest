import type { Spot } from "./api";

// Anchor points (centre of the hidden photo), spread around the frame.
const ANCHORS = [
  [0.5, 0.15], [0.2, 0.2], [0.8, 0.2],
  [0.18, 0.5], [0.5, 0.45], [0.82, 0.5],
  [0.25, 0.78], [0.55, 0.8], [0.78, 0.75],
];

/** A random spot that is clearly away from every spot in `avoid`. */
export function randomSpot(...avoid: (Spot | undefined)[]): Spot {
  const s = 0.12 + Math.random() * 0.1;
  const all = ANCHORS.map(([cx, cy]) => ({ x: cx - s / 2, y: cy - s / 2, s }));
  const far = all.filter((a) =>
    avoid.every((b) => !b || Math.hypot(a.x + s / 2 - b.x - b.s / 2, a.y + s / 2 - b.y - b.s / 2) > 0.25),
  );
  const pool = far.length ? far : all;
  return pool[Math.floor(Math.random() * pool.length)];
}
