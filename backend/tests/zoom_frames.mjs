// Prints, for every frame, what the live preview (frontend/src/zoom.ts) draws.
// Input on stdin: {"spots": [...], "seconds": [...]}. Needs Node 22.18+ (runs .ts directly).
import { readFileSync } from "node:fs";

const zoom = new URL("../../frontend/src/zoom.ts", import.meta.url);
const { layout, segmentFrames, locate, WIDTH, HEIGHT } = await import(zoom.href);
const cfg = JSON.parse(readFileSync(0, "utf8"));
const widths = [WIDTH * 2]; // pyramid sizes, as in render.py's load_cover
while (widths.at(-1) > 32) widths.push(Math.max(1, Math.round(widths.at(-1) / 2)));
const frames = segmentFrames(cfg.seconds);
const total = frames.reduce((a, b) => a + b, 0);
const out = [];
for (let n = 0; n < total; n++) {
  const { k, f } = locate(frames, n);
  out.push(layout(cfg.spots, k, f, frames[k]).map(({ i, x, y, scale }) => {
    let level = 0;
    while (level + 1 < widths.length && widths[level + 1] >= scale * WIDTH) level++;
    return { i, x: x * WIDTH, y: y * HEIGHT, w: scale * WIDTH, level_w: widths[level] };
  }));
}
process.stdout.write(JSON.stringify(out));
