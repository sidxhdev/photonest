import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { Photo } from "./api";
import { HEIGHT, WIDTH, layout, locate, segmentFrames } from "./zoom";

/**
 * Like load_cover() in render.py: centre-crop to the frame shape at twice the frame size,
 * then halve repeatedly so tiny nested photos are drawn from a small copy (no shimmer).
 */
async function buildPyramid(url: string, w: number, h: number) {
  const img = new Image();
  img.src = url;
  await img.decode();
  const aspect = w / h;
  let sw = img.naturalWidth;
  let sh = sw / aspect;
  if (sh > img.naturalHeight) { sh = img.naturalHeight; sw = sh * aspect; }
  const levels = [await createImageBitmap(img, (img.naturalWidth - sw) / 2, (img.naturalHeight - sh) / 2, sw, sh,
    { resizeWidth: w * 2, resizeHeight: h * 2, resizeQuality: "high" })];
  while (levels[levels.length - 1].width > 32) {
    const last = levels[levels.length - 1];
    levels.push(await createImageBitmap(last, {
      resizeWidth: Math.max(1, Math.round(last.width / 2)),
      resizeHeight: Math.max(1, Math.round(last.height / 2)),
      resizeQuality: "high",
    }));
  }
  return levels;
}

const cache = new Map<string, Promise<ImageBitmap[]>>(); // key: `${url}|${width}`

function pyramid(url: string, w: number, h: number) {
  const key = `${url}|${w}`;
  let levels = cache.get(key);
  if (!levels) {
    levels = buildPyramid(url, w, h);
    cache.set(key, levels);
  }
  return levels;
}

/** Free the preview copies of a photo that was removed. */
export function forgetPreview(url: string) {
  for (const [key, levels] of cache) {
    if (key.startsWith(`${url}|`)) {
      cache.delete(key);
      levels.then((l) => l.forEach((b) => b.close())).catch(() => {});
    }
  }
}

export default function Preview({ photos, frame, onReady, onClick }: {
  photos: Photo[];
  frame: number;
  onReady: () => void;
  onClick: () => void;
}) {
  const stage = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [size, setSize] = useState<{ w: number; h: number } | null>(null);
  const [levels, setLevels] = useState<Map<string, ImageBitmap[]>>(new Map());
  const urls = photos.map((p) => p.url).join("\n");
  const ready = size !== null && photos.every((p) => levels.has(p.url));

  // Draw at the on-screen pixel size (at most the video's own 1080 px).
  useLayoutEffect(() => {
    const w = Math.min(WIDTH, Math.round(stage.current!.clientWidth * (window.devicePixelRatio || 1)));
    setSize({ w, h: Math.round((w * HEIGHT) / WIDTH) });
  }, []);

  useEffect(() => {
    if (!size) return;
    let live = true;
    Promise.all(photos.map((p) => pyramid(p.url, size.w, size.h).then((l) => [p.url, l] as const)))
      .then((entries) => { if (live) setLevels(new Map(entries)); })
      .catch(() => {});
    return () => { live = false; };
  }, [size, urls]);

  useEffect(() => { if (ready) onReady(); }, [ready]);

  useEffect(() => {
    if (!ready || !size || photos.length < 2) return;
    const ctx = canvas.current!.getContext("2d")!;
    ctx.imageSmoothingQuality = "high";
    const frames = segmentFrames(photos.map((p) => p.seconds));
    const { k, f } = locate(frames, frame);
    const spots = photos.map((p) => p.spot);
    for (const { i, x, y, scale } of layout(spots, k, f, frames[k])) {
      const pyr = levels.get(photos[i].url)!;
      let level = 0; // same level choice as render.py
      while (level + 1 < pyr.length && pyr[level + 1].width >= scale * size.w) level++;
      ctx.drawImage(pyr[level], x * size.w, y * size.h, scale * size.w, scale * size.h);
    }
  }, [frame, ready, size, levels, photos]);

  return (
    <div ref={stage} className="stage preview" onClick={onClick} title="Click to pause">
      {size && <canvas ref={canvas} width={size.w} height={size.h} />}
      {!ready && <div className="preview-loading"><span className="spinner" />Preparing preview…</div>}
    </div>
  );
}
