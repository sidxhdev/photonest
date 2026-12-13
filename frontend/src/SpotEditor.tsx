import { useRef, type PointerEvent } from "react";
import type { Caption, Photo, Spot } from "./api";

const clamp = (v: number, min: number, max: number) => Math.min(Math.max(v, min), max);

type Drag = { mode: "move" | "resize"; px: number; py: number; spot: Spot };

export default function SpotEditor({ photo, previous, onChange, texts, onText }: {
  photo: Photo; previous: Photo; onChange: (spot: Spot) => void;
  texts: Caption[]; onText: (id: string, patch: Partial<Caption>) => void;
}) {
  const textDrag = useRef("");
  const stage = useRef<HTMLDivElement>(null);
  const drag = useRef<Drag | null>(null);
  const { x, y, s } = photo.spot;

  const start = (mode: Drag["mode"]) => (e: PointerEvent) => {
    e.stopPropagation();
    stage.current!.setPointerCapture(e.pointerId);
    drag.current = { mode, px: e.clientX, py: e.clientY, spot: photo.spot };
  };

  const move = (e: PointerEvent) => {
    if (textDrag.current) {
      const r = stage.current!.getBoundingClientRect();
      onText(textDrag.current, {
        x: clamp((e.clientX - r.left) / r.width, 0, 1),
        y: clamp((e.clientY - r.top) / r.height, 0, 1),
      });
      return;
    }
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

  const stop = () => { drag.current = null; textDrag.current = ""; };

  return (
    <div ref={stage} className="stage" onPointerMove={move} onPointerUp={stop} onPointerCancel={stop}>
      <img src={photo.url} alt="Selected" draggable={false} />
      <div className="spot" onPointerDown={start("move")}
        style={{ left: `${x * 100}%`, top: `${y * 100}%`, width: `${s * 100}%`, height: `${s * 100}%` }}>
        <img src={previous.url} alt="Previous" draggable={false} />
        <span className="handle" onPointerDown={start("resize")} />
      </div>
      {texts.map((t) => (
        <span key={t.id} className="caption"
          style={{ left: `${t.x * 100}%`, top: `${t.y * 100}%`, fontSize: `${t.size * 70}cqw` }}
          onPointerDown={(e) => {
            stage.current!.setPointerCapture(e.pointerId);
            textDrag.current = t.id;
          }}>
          {t.text}
        </span>
      ))}
    </div>
  );
}
