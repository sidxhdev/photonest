import { useRef, type PointerEvent } from "react";
import type { Photo, Spot } from "./api";

const clamp = (v: number, min: number, max: number) => Math.min(Math.max(v, min), max);

type Drag = { mode: "move" | "resize"; px: number; py: number; spot: Spot };

export default function SpotEditor({ photo, previous, onChange }: {
  /** The photo hidden inside this one; none for the first photo. */
  photo: Photo; previous?: Photo; onChange: (spot: Spot) => void;
}) {
  const stage = useRef<HTMLDivElement>(null);
  const drag = useRef<Drag | null>(null);
  const { x, y, s } = photo.spot;

  const start = (mode: Drag["mode"]) => (e: PointerEvent) => {
    e.stopPropagation();
    stage.current!.setPointerCapture(e.pointerId);
    drag.current = { mode, px: e.clientX, py: e.clientY, spot: photo.spot };
  };

  const move = (e: PointerEvent) => {
    const d = drag.current;
    if (!d) return;
    const box = stage.current!.getBoundingClientRect();
    const dx = (e.clientX - d.px) / box.width;
    const dy = (e.clientY - d.py) / box.height;
    const from = d.spot;
    if (d.mode === "move") {
      onChange({ s: from.s, x: clamp(from.x + dx, 0, 1 - from.s), y: clamp(from.y + dy, 0, 1 - from.s) });
    } else {
      const max = Math.min(0.6, 1 - from.x, 1 - from.y);
      onChange({ ...from, s: clamp(from.s + Math.max(dx, dy), 0.08, max) });
    }
  };

  const stop = () => { drag.current = null; };

  return (
    <div ref={stage} className="stage" onPointerMove={move} onPointerUp={stop} onPointerCancel={stop}>
      <img src={photo.url} alt="Selected" draggable={false} />
      {previous && (
        <div className="spot" onPointerDown={start("move")}
          style={{ left: `${x * 100}%`, top: `${y * 100}%`, width: `${s * 100}%`, height: `${s * 100}%` }}>
          <img src={previous.url} alt="Previous" draggable={false} />
          <span className="handle" onPointerDown={start("resize")} />
        </div>
      )}
    </div>
  );
}
