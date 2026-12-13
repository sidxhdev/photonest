import { useEffect, useRef, type PointerEvent } from "react";
import type { Photo } from "./api";
import { fmt } from "./format";
import Icon from "./icons";

type Drag = { id: string; mode: "order" | "duration"; px: number; perSecond: number; seconds: number };

const round = (v: number) => Math.round(v * 10) / 10;
const clamp = (v: number, min: number, max: number) => Math.min(Math.max(v, min), max);

export default function Timeline({ photos, selectedId, time, playing, live, onSelect, onScrub, onReorder, onDuration }: {
  photos: Photo[];
  selectedId: string;
  /** Where the playhead is, in seconds. */
  time: number;
  /** Auto-scroll to keep the playhead in view. */
  playing: boolean;
  /** The preview is showing (the playhead follows it without easing). */
  live: boolean;
  onSelect: (id: string) => void;
  /** The user drags the playhead or along the ruler. */
  onScrub: (seconds: number, phase: "start" | "move" | "end") => void;
  onReorder: (fromId: string, toId: string) => void;
  onDuration: (id: string, seconds: number) => void;
}) {
  const track = useRef<HTMLDivElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const ruler = useRef<HTMLDivElement>(null);
  const scrubbing = useRef(false);
  const drag = useRef<Drag | null>(null);
  const total = photos.reduce((sum, p) => sum + p.seconds, 0);
  const pct = (seconds: number) => `${(seconds / total) * 100}%`;

  const playhead = Math.min(time, total);

  // Keep the playhead in view while the preview plays.
  useEffect(() => {
    const el = scroller.current;
    if (!playing || !el || !track.current) return;
    const x = (playhead / total) * track.current.offsetWidth;
    if (x < el.scrollLeft || x > el.scrollLeft + el.clientWidth - 48) el.scrollLeft = Math.max(0, x - 48);
  }, [playhead, playing, total]);

  const step = total <= 20 ? 1 : total <= 60 ? 2 : total <= 120 ? 5 : 10;
  const ticks: number[] = [];
  for (let i = 0; (i * step) / 2 <= total; i++) ticks.push((i * step) / 2);

  const start = (e: PointerEvent, d: Pick<Drag, "id" | "mode"> & Partial<Drag>) => {
    e.stopPropagation();
    // Capture on the track: it stays in place while blocks are reordered.
    track.current!.setPointerCapture(e.pointerId);
    drag.current = { seconds: 0, ...d, px: e.clientX, perSecond: track.current!.offsetWidth / total };
  };

  const move = (e: PointerEvent) => {
    const d = drag.current;
    if (!d) return;
    if (d.mode === "duration") {
      onDuration(d.id, round(clamp(d.seconds + (e.clientX - d.px) / d.perSecond, 0.5, 6)));
    } else {
      const over = document.elementFromPoint(e.clientX, e.clientY)?.closest<HTMLElement>("[data-id]");
      if (over?.dataset.id && over.dataset.id !== d.id) onReorder(d.id, over.dataset.id);
    }
  };

  const stop = () => { drag.current = null; };

  const timeAt = (clientX: number) => {
    const r = ruler.current!.getBoundingClientRect();
    return clamp((clientX - r.left) / r.width, 0, 1) * total;
  };
  const scrubStart = (e: PointerEvent) => {
    e.stopPropagation();
    ruler.current!.setPointerCapture(e.pointerId); // keep receiving moves outside the ruler
    scrubbing.current = true;
    onScrub(timeAt(e.clientX), "start");
  };
  const scrubMove = (e: PointerEvent) => { if (scrubbing.current) onScrub(timeAt(e.clientX), "move"); };
  const scrubEnd = (e: PointerEvent) => {
    if (!scrubbing.current) return;
    scrubbing.current = false;
    onScrub(timeAt(e.clientX), "end");
  };

  return (
    <section className={live ? "timeline live" : "timeline"} aria-label="Timeline">
      <header className="tl-bar">
        <h2 className="panel-title">Timeline</h2>
        <span className="tl-time"><b>{fmt(playhead)}</b> / {fmt(total)}</span>
        <span className="tl-hint">Drag clips to reorder · drag a right edge to change time · drag the time marker to scrub · Space plays</span>
      </header>
      <div className="tl-body">
        <div className="tl-labels">
          <div className="tl-label ruler-row" />
          <div className="tl-label row-clips"><Icon name="image" /><span>Photos</span></div>
        </div>
        <div ref={scroller} className="tl-scroll">
          <div ref={track} className="tl-track" style={{ minWidth: total * 56 }}
            onPointerMove={move} onPointerUp={stop} onPointerCancel={stop}>
            <div ref={ruler} className="ruler ruler-row" onPointerDown={scrubStart} onPointerMove={scrubMove}
              onPointerUp={scrubEnd} onPointerCancel={scrubEnd}>
              {ticks.map((t, i) => (
                <i key={i} className={i % 2 ? "tick" : "tick major"} style={{ left: pct(t) }}>
                  {i % 2 ? null : <span>{t}s</span>}
                </i>
              ))}
            </div>

            <div className="lane clips row-clips">
              {photos.map((p, i) => (
                <div key={p.id} data-id={p.id} className={p.id === selectedId ? "clip active" : "clip"}
                  style={{ width: pct(p.seconds), backgroundImage: `url(${p.url})` }}
                  onPointerDown={(e) => { onSelect(p.id); start(e, { id: p.id, mode: "order" }); }}>
                  <span className="clip-label">{i + 1}</span>
                  <span className="clip-dur">{p.seconds.toFixed(1)}s</span>
                  <i className="grip end" onPointerDown={(e) => {
                    onSelect(p.id);
                    start(e, { id: p.id, mode: "duration", seconds: p.seconds });
                  }} />
                </div>
              ))}
            </div>

            <div className="playhead" style={{ left: pct(playhead) }}>
              <span onPointerDown={scrubStart} title="Drag to scrub">{fmt(playhead)}</span>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
