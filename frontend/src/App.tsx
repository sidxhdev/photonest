import { useState } from "react";
import { getJob, startRender, type Caption, type Job, type Photo, type Spot } from "./api";
import { randomSpot } from "./spots";
import SpotEditor from "./SpotEditor";
import Timeline from "./Timeline";

export default function App() {
  const [photos, setPhotos] = useState<Photo[]>([]);
  const [texts, setTexts] = useState<Caption[]>([
    { id: "left", text: "my 2026", x: 0.13, y: 0.5, size: 0.055, start: 0, end: null },
    { id: "right", text: "in pictures", x: 0.85, y: 0.5, size: 0.055, start: 0, end: null },
  ]);
  const [selectedId, setSelectedId] = useState("");
  const [music, setMusic] = useState<File | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [jobId, setJobId] = useState("");
  const [error, setError] = useState("");
  const busy = job?.status === "queued" || job?.status === "rendering";

  const add = (files: FileList | null) => {
    const picked = Array.from(files ?? []);
    setPhotos((old) => {
      const next = [...old];
      for (const file of picked.slice(0, 40 - old.length)) {
        next.push({
          id: crypto.randomUUID(), file, url: URL.createObjectURL(file),
          spot: randomSpot(next[next.length - 1]?.spot), seconds: 1.4,
        });
      }
      return next;
    });
  };

  const shuffle = () =>
    setPhotos((old) => {
      let last: Spot | undefined;
      return old.map((p) => ({ ...p, spot: (last = randomSpot(last, p.spot)) }));
    });

  const found = photos.findIndex((p) => p.id === selectedId);
  const index = found < 0 ? 0 : found;
  const selected = photos[index];
  const previous = photos[(index - 1 + photos.length) % photos.length];

  const update = (id: string, patch: Partial<Photo>) =>
    setPhotos((old) => old.map((p) => (p.id === id ? { ...p, ...patch } : p)));

  const updateText = (id: string, patch: Partial<Caption>) =>
    setTexts((old) => old.map((t) => (t.id === id ? { ...t, ...patch } : t)));

  const total = photos.reduce((sum, p) => sum + p.seconds, 0);
  const shownFrom = photos.slice(0, index).reduce((sum, p) => sum + p.seconds, 0);

  const addText = () =>
    setTexts((old) => [...old, {
      id: crypto.randomUUID(), text: "New text", x: 0.5, y: 0.85, size: 0.06,
      start: Math.round(shownFrom * 10) / 10,
      end: Math.round((shownFrom + (selected?.seconds ?? 2)) * 10) / 10,
    }]);

  const reorder = (fromId: string, toId: string) =>
    setPhotos((old) => {
      const next = [...old];
      const from = next.findIndex((p) => p.id === fromId);
      const to = next.findIndex((p) => p.id === toId);
      if (from < 0 || to < 0) return old;
      next.splice(to, 0, ...next.splice(from, 1));
      return next;
    });

  async function generate() {
    setError("");
    setJobId("");
    setJob({ status: "queued", progress: 0 });
    try {
      const { id } = await startRender(photos, texts, music);
      let current: Job;
      do {
        await new Promise((r) => setTimeout(r, 1000));
        current = await getJob(id);
        setJob(current);
      } while (current.status === "queued" || current.status === "rendering");
      if (current.status === "error") setError(current.error ?? "Render failed");
      else setJobId(id);
    } catch (e) {
      setJob(null);
      setError((e as Error).message);
    }
  }

  return (
    <main>
      <h1>PhotoNest</h1>
      <p>Add 2 to 40 photos. Each gets a different hiding spot. Drag the small photo to move it, drag its corner to resize.</p>
      <input type="file" accept="image/jpeg,image/png,image/webp" multiple onChange={(e) => add(e.target.files)} />

      {selected && (
        <>
          <h2>Photo {index + 1} of {photos.length}</h2>
          <SpotEditor photo={selected} previous={previous} onChange={(spot) => update(selected.id, { spot })}
            texts={texts.filter((t) => t.start < shownFrom + selected.seconds && (t.end ?? total) > shownFrom)}
            onText={updateText} />
          <label>Time on screen: {selected.seconds.toFixed(1)}s
            <input type="range" min={0.5} max={6} step={0.1} value={selected.seconds}
              onChange={(e) => update(selected.id, { seconds: Number(e.target.value) })} />
          </label>
          <button onClick={shuffle}>Shuffle positions</button>
          <button onClick={() => setPhotos((o) => o.filter((p) => p.id !== selected.id))}>Remove photo</button>
          <Timeline photos={photos} texts={texts} onText={updateText} selectedId={selected.id} onSelect={setSelectedId}
            onReorder={reorder} onDuration={(id, seconds) => update(id, { seconds })} />
        </>
      )}

      <h2>Text</h2>
      {texts.map((t) => (
        <fieldset key={t.id}>
          <input aria-label="Text" value={t.text} maxLength={60} onChange={(e) => updateText(t.id, { text: e.target.value })} />
          <label>Size
            <input type="range" min={0.03} max={0.2} step={0.005} value={t.size}
              onChange={(e) => updateText(t.id, { size: Number(e.target.value) })} />
          </label>
          <label>From (s)
            <input type="number" min={0} step={0.1} value={t.start}
              onChange={(e) => updateText(t.id, { start: Math.max(0, Number(e.target.value)) })} />
          </label>
          <label>To (s)
            <input type="number" min={0} step={0.1} value={t.end ?? ""} placeholder="end"
              onChange={(e) => updateText(t.id, { end: e.target.value === "" ? null : Math.max(0, Number(e.target.value)) })} />
          </label>
          <button onClick={() => setTexts((old) => old.filter((o) => o.id !== t.id))}>Delete text</button>
        </fieldset>
      ))}
      <button onClick={addText}>Add text</button>

      <label>Music (optional) <input type="file" accept="audio/*" onChange={(e) => setMusic(e.target.files?.[0] ?? null)} /></label>

      <button className="primary" disabled={photos.length < 2 || busy} onClick={generate}>
        {busy ? `Rendering ${Math.round((job?.progress ?? 0) * 100)}%` : "Make video"}
      </button>
      {error && <p role="alert">{error}</p>}
      {jobId && (
        <>
          <video src={`/api/renders/${jobId}/video`} controls loop autoPlay muted playsInline />
          <a href={`/api/renders/${jobId}/video`} download>Download MP4</a>
        </>
      )}
    </main>
  );
}
