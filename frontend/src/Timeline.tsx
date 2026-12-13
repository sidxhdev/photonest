import { useRef, type PointerEvent } from "react";
import type { Caption, Photo } from "./api";

type Drag = {
  id: string; mode: "order" | "duration" | "textMove" | "textEnd";
  px: number; perSecond: number; seconds: number; start: number; end: number;
};

const round = (v: number) => Math.round(v * 10) / 10;

export default function Timeline({ photos, texts, selectedId, onSelect, onReorder, onDuration, onText }: {
  photos: Photo[];
  texts: Caption[];
  selectedId: string;
  onSelect: (id: string) => void;
  onReorder: (fromId: string, toId: string) => void;
  onDuration: (id: string, seconds: number) => void;
  onText: (id: string, patch: Partial<Caption>) => void;
}) {
  const track = useRef<HTMLDivElement>(null);
  const drag = useRef<Drag | null>(null);
  const total = photos.reduce((sum, p) => sum + p.seconds, 0);
  const pct = (seconds: number) => `${(seconds / total) * 100}%`;

  const start = (e: PointerEvent, d: Pick<Drag, "id" | "mode"> & Partial<Drag>) => {
    e.stopPropagation();
    // Capture on the track: it stays in place while blocks are reordered.
    track.current!.setPointerCapture(e.pointerId);
    drag.current = {
      seconds: 0, start: 0, end: 0, ...d,
      px: e.clientX, perSecond: track.current!.offsetWidth / total,
    };
  };

  const move = (e: PointerEvent) => {
    const d = drag.current;
    if (!d) return;
    const delta = (e.clientX - d.px) / d.perSecond;
    if (d.mode === "duration") {
      onDuration(d.id, round(Math.min(Math.max(d.seconds + delta, 0.5), 6)));
    } else if (d.mode === "textEnd") {
      onText(d.id, { end: round(Math.min(Math.max(d.end + delta, d.start + 0.2), total)) });
    } else if (d.mode === "textMove") {
      const length = d.end - d.start;
      const from = round(Math.min(Math.max(d.start + delta, 0), Math.max(total - length, 0)));
      onText(d.id, { start: from, end: round(from + length) });
    } else {
      const over = document.elementFromPoint(e.clientX, e.clientY)?.closest<HTMLElement>("[data-id]");
      if (over?.dataset.id && over.dataset.id !== d.id) onReorder(d.id, over.dataset.id);
    }
  };

  const stop = () => { drag.current = null; };

  return (
    <section>
      <p>Timeline: {total.toFixed(1)}s. Drag blocks to move them, drag a right edge to change the time.</p>
      <div className="scroll">
        <div ref={track} style={{ minWidth: total * 40 }}
          onPointerMove={move} onPointerUp={stop} onPointerCancel={stop}>
          <div className="track">
            {photos.map((p, i) => (
              <div key={p.id} data-id={p.id} className={p.id === selectedId ? "clip active" : "clip"}
                style={{ width: pct(p.seconds), backgroundImage: `url(${p.url})` }}
                onPointerDown={(e) => { onSelect(p.id); start(e, { id: p.id, mode: "order" }); }}>
                <span>{i + 1} · {p.seconds.toFixed(1)}s</span>
                <i className="edge" onPointerDown={(e) => start(e, { id: p.id, mode: "duration", seconds: p.seconds })} />
              </div>
            ))}
          </div>
          {texts.map((t) => {
            const from = Math.min(t.start, total);
            const to = Math.max(from, Math.min(t.end ?? total, total));
            const info = { id: t.id, start: from, end: to };
            return (
              <div key={t.id} className="textrow">
                <div className="textbar" style={{ marginLeft: pct(from), width: pct(to - from) }}
                  onPointerDown={(e) => start(e, { ...info, mode: "textMove" })}>
                  {t.text}
                  <i className="edge" onPointerDown={(e) => start(e, { ...info, mode: "textEnd" })} />
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </section>
  );
}
