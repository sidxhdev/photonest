/**
 * Frame math for the zoom-out video, ported line for line from backend/render.py
 * so the live preview shows exactly the frames the exported video will have.
 * If you change render.py, change this file too.
 */
import type { Spot } from "./api";

export const FPS = 30;
export const DEPTH = 3; // nested photos drawn inside each other
export const WIDTH = 1080;
export const HEIGHT = 756;

/** Python's round(): halves go to the even neighbour. */
export function pyRound(x: number) {
  const f = Math.floor(x);
  const diff = x - f;
  if (diff !== 0.5) return diff > 0.5 ? f + 1 : f;
  return f % 2 === 0 ? f : f + 1;
}

/** Frames per segment: `steps = max(2, round(seconds[k] * fps))`. */
export const segmentFrames = (seconds: number[]) => seconds.map((s) => Math.max(2, pyRound(s * FPS)));

/** Which segment k a frame number falls in, and the frame f inside it. */
export function locate(frames: number[], frame: number) {
  const total = frames.reduce((a, b) => a + b, 0);
  let f = Math.min(Math.max(frame, 0), total - 1);
  for (let k = 0; k < frames.length; k++) {
    if (f < frames[k]) return { k, f };
    f -= frames[k];
  }
  return { k: frames.length - 1, f: frames[frames.length - 1] - 1 };
}

/** Photo i drawn with its top-left at (x, y) and `scale` times the frame size; all fractions of the frame. */
export type Placement = { i: number; x: number; y: number; scale: number };

/**
 * What to draw for frame f of segment k, outermost photo first.
 * Segment k starts filled by photo k and zooms out until photo k+1 fills the frame.
 * The last segment holds the last photo, full frame: the video does not loop.
 */
export function layout(spots: Spot[], k: number, f: number, steps: number): Placement[] {
  const n = spots.length;
  let i = k;
  let x = 0;
  let y = 0;
  let scale = 1;
  if (k < n - 1) {
    const { x: sx, y: sy, s } = spots[k + 1];
    let t = f / steps;
    t = 0.5 * t + 0.5 * t * t * (3 - 2 * t); // gentle ease, never fully stops
    const view = s ** (1 - t); // exponential = constant-speed zoom
    const a = (1 - view) / (1 - s); // keeps one fixed point on screen
    i = k + 1;
    x = (-sx * a) / view;
    y = (-sy * a) / view;
    scale = 1 / view;
  }

  const out: Placement[] = [];
  for (let depth = DEPTH; ; depth--) {
    if (scale * WIDTH < 2) break;
    out.push({ i, x, y, scale });
    if (depth === 0 || i === 0) break; // photo 0 is the first: nothing hides inside it
    const spot = spots[i];
    x += spot.x * scale;
    y += spot.y * scale;
    scale *= spot.s;
    i -= 1;
  }
  return out;
}
