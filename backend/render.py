"""Infinite zoom-out renderer.

Each photo i has a "spot" (x, y, s): where the PREVIOUS photo sits inside it,
as fractions of the frame (x, y = top-left, s = size). Indexes wrap, so the video loops.
"""
import subprocess
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

DEPTH = 3  # how many nested photos are drawn inside each other


def load_cover(path: Path, w: int, h: int) -> list[np.ndarray]:
    """Centre-crop to the frame shape and build a pyramid (avoids shimmer when tiny)."""
    img = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    img = ImageOps.fit(img, (w * 2, h * 2), Image.LANCZOS)
    pyramid = [cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)]
    while pyramid[-1].shape[1] > 32:
        pyramid.append(cv2.resize(pyramid[-1], None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA))
    return pyramid


def draw(canvas, photos, spots, i, x, y, scale, depth):
    """Draw photo i with top-left (x, y), `scale` times the frame size; then its child."""
    h, w = canvas.shape[:2]
    if scale * w < 2:
        return
    pyr = photos[i]
    level = 0
    while level + 1 < len(pyr) and pyr[level + 1].shape[1] >= scale * w:
        level += 1
    src = pyr[level]
    m = np.float32([[scale * w / src.shape[1], 0, x], [0, scale * h / src.shape[0], y]])
    cv2.warpAffine(src, m, (w, h), dst=canvas, flags=cv2.INTER_LINEAR,
                   borderMode=cv2.BORDER_TRANSPARENT)
    if depth > 0:
        sx, sy, s = spots[i]
        draw(canvas, photos, spots, (i - 1) % len(photos),
             x + sx * scale * w, y + sy * scale * h, scale * s, depth - 1)


def text_layer(w, h, item, fps):
    """Pre-draw one text once; returns (first frame, end frame, region, colour, keep)."""
    layer = Image.new("RGBA", (w, h))
    d = ImageDraw.Draw(layer)
    px = max(8, round(item["size"] * h))
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", px)
    except OSError:
        font = ImageFont.load_default(px)
    d.text((item["x"] * w, item["y"] * h), item["text"], font=font, anchor="mm", fill="white",
           stroke_width=1, stroke_fill=(0, 0, 0, 90))
    box = layer.getbbox()
    if not box:
        return None
    a = np.array(layer.crop(box)).astype(np.float32)
    alpha = a[..., 3:] / 255
    end = float("inf") if item["end"] is None else item["end"] * fps
    region = (slice(box[1], box[3]), slice(box[0], box[2]))
    return item["start"] * fps, end, region, a[..., 2::-1] * alpha, 1 - alpha


def render(paths, spots, out: Path, *, width=1080, height=756, fps=30,
           seconds: list[float], texts: list[dict] = (), music: Path | None = None, on_progress=None):
    n = len(paths)
    photos = [load_cover(p, width, height) for p in paths]
    layers = [layer for t in texts if (layer := text_layer(width, height, t, fps))]
    number = 0  # frames written so far

    cmd = ["ffmpeg", "-y", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{width}x{height}", "-r", str(fps), "-i", "-"]
    if music:
        cmd += ["-stream_loop", "-1", "-i", str(music), "-map", "0:v", "-map", "1:a",
                "-c:a", "aac", "-shortest"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", "-movflags", "+faststart", str(out)]

    ff = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    canvas = np.zeros((height, width, 3), np.uint8)
    # Segment k: start filled by photo k, zoom out until photo k+1 fills the frame.
    for k in range(n):
        outer = (k + 1) % n
        sx, sy, s = spots[outer]
        steps = max(2, round(seconds[k] * fps))  # time on screen for photo k
        for f in range(steps):
            t = f / steps
            t = 0.5 * t + 0.5 * t * t * (3 - 2 * t)  # gentle ease, never fully stops
            view = s ** (1 - t)                       # exponential = constant-speed zoom
            a = (1 - view) / (1 - s)                  # keeps one fixed point on screen
            draw(canvas, photos, spots, outer,
                 -sx * a * width / view, -sy * a * height / view, 1 / view, DEPTH)
            frame = canvas.copy()
            for first, end, region, colour, keep in layers:
                if first <= number < end:
                    frame[region] = (frame[region] * keep + colour).astype(np.uint8)
            ff.stdin.write(frame.tobytes())
            number += 1
        if on_progress:
            on_progress((k + 1) / n)
    ff.stdin.close()
    if ff.wait() != 0:
        raise RuntimeError("ffmpeg failed")
