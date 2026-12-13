import { useEffect, useRef, useState, type CSSProperties, type DragEvent, type FormEvent } from "react";
import { getJob, resolve, startRender, type Job, type Photo, type Spot, type User } from "./api";
import { fmt } from "./format";
import Icon, { Logo } from "./icons";
import Preview, { forgetPreview } from "./Preview";
import { randomSpot } from "./spots";
import SpotEditor from "./SpotEditor";
import Timeline from "./Timeline";
import { FPS, locate, segmentFrames } from "./zoom";

const ACCEPT = ["image/jpeg", "image/png", "image/webp"];
const MAX_PHOTOS = 15;
const DEFAULT_SECONDS = 2.5;
const RENDERS_PER_DAY = 5; // must match PHOTONEST_RENDERS_PER_EMAIL on the server
const USER_KEY = "photonest:user"; // name and email, remembered in this browser only

function savedUser(): User {
  try {
    const u = JSON.parse(localStorage.getItem(USER_KEY) ?? "{}");
    return { name: typeof u.name === "string" ? u.name : "", email: typeof u.email === "string" ? u.email : "" };
  } catch {
    return { name: "", email: "" };
  }
} // time on screen for a new photo; the user adjusts it per photo
const percent = (v: number) => `${Math.round(v * 100)}%`;

function Range({ label, value, min, max, step, display, onChange }: {
  label: string; value: number; min: number; max: number; step: number; display: string;
  onChange: (value: number) => void;
}) {
  const fill = max > min ? ((value - min) / (max - min)) * 100 : 100;
  return (
    <label className="field">
      <span className="field-head">{label}<output>{display}</output></span>
      <input type="range" min={min} max={max} step={step} value={value}
        style={{ "--fill": `${fill}%` } as CSSProperties}
        onChange={(e) => onChange(Number(e.target.value))} />
    </label>
  );
}

export default function App() {
  const [photos, setPhotos] = useState<Photo[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [job, setJob] = useState<Job | null>(null);
  const [result, setResult] = useState<Job | null>(null); // the finished video, with its links
  const [remaining, setRemaining] = useState<number | null>(null);
  const [showResult, setShowResult] = useState(false);
  const [user, setUser] = useState<User>(savedUser);
  const [askDetails, setAskDetails] = useState(false);
  const [uploaded, setUploaded] = useState(0); // fraction of photo bytes sent
  const [error, setError] = useState("");
  const [dragOver, setDragOver] = useState(false);
  const [uploading, setUploading] = useState(false);
  const busy = uploading || job?.status === "queued" || job?.status === "rendering";
  const progress = job?.progress ?? 0;
  const busyLabel = uploading ? `Uploading ${Math.round(uploaded * 100)}%`
    : job?.status === "queued" ? "Starting…"
    : `Rendering ${Math.round(progress * 100)}%`;

  // "edit" shows the drag editor; "preview" shows the video frame `frame`, playing or paused.
  const [view, setView] = useState<"edit" | "preview">("edit");
  const [playing, setPlaying] = useState(false);
  const [loaded, setLoaded] = useState(false); // preview images are ready
  const [frame, setFrame] = useState(0);
  const [clockKey, setClockKey] = useState(0); // bump to restart the clock after a jump
  const frameRef = useRef(0);
  frameRef.current = frame;
  const resumeAfterScrub = useRef(false);
  const previewing = view === "preview";

  const add = (files: FileList | null) => {
    const picked = Array.from(files ?? []).filter((f) => ACCEPT.includes(f.type));
    if (!picked.length) return;
    setPhotos((old) => {
      const next = [...old];
      for (const file of picked.slice(0, MAX_PHOTOS - old.length)) {
        next.push({
          id: crypto.randomUUID(), file, url: URL.createObjectURL(file),
          spot: randomSpot(next[next.length - 1]?.spot), seconds: DEFAULT_SECONDS,
        });
      }
      return next;
    });
  };

  const removePhoto = (id: string) => {
    const gone = photos.find((p) => p.id === id);
    if (gone) { URL.revokeObjectURL(gone.url); forgetPreview(gone.url); }
    setPhotos((old) => old.filter((p) => p.id !== id));
  };

  const shuffle = () =>
    setPhotos((old) => {
      let last: Spot | undefined;
      return old.map((p) => ({ ...p, spot: (last = randomSpot(last, p.spot)) }));
    });

  const found = photos.findIndex((p) => p.id === selectedId);
  const index = found < 0 ? 0 : found;
  const selected = photos[index];
  const previous = index > 0 ? photos[index - 1] : undefined; // the first photo has nothing inside it
  const isLast = index === photos.length - 1;

  const update = (id: string, patch: Partial<Photo>) =>
    setPhotos((old) => old.map((p) => (p.id === id ? { ...p, ...patch } : p)));

  const total = photos.reduce((sum, p) => sum + p.seconds, 0);
  const shownFrom = photos.slice(0, index).reduce((sum, p) => sum + p.seconds, 0);

  const frames = segmentFrames(photos.map((p) => p.seconds));
  const totalFrames = frames.reduce((a, b) => a + b, 0);
  const startFrame = (i: number) => frames.slice(0, i).reduce((a, b) => a + b, 0);
  const lastFrame = Math.max(0, totalFrames - 1);
  const shown = Math.min(frame, lastFrame); // durations may have shrunk since the last frame
  const lastRef = useRef(lastFrame);
  lastRef.current = lastFrame;

  // Clock: one video frame every 1/30 s, stopping on the last frame (no loop).
  useEffect(() => {
    if (!previewing || !playing || !loaded) return;
    const from = Math.min(frameRef.current, lastRef.current);
    const start = performance.now();
    let raf = 0;
    const tick = (now: number) => {
      const f = from + Math.floor(((now - start) / 1000) * FPS);
      if (f >= lastRef.current) {
        setFrame(lastRef.current);
        setPlaying(false);
        return;
      }
      setFrame(f);
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [previewing, playing, loaded, clockKey]);

  const seekFrame = (f: number) => {
    frameRef.current = f;
    setFrame(f);
    if (playing) setClockKey((k) => k + 1);
  };

  const play = () => {
    if (photos.length < 2) return;
    if (!previewing) seekFrame(startFrame(index)); // start from the photo being edited
    else if (shown >= lastFrame) seekFrame(0); // ended: play again from the start
    setView("preview");
    setPlaying(true);
  };

  const pause = () => setPlaying(false);

  const toEdit = () => { setView("edit"); setPlaying(false); setLoaded(false); };

  /** Selecting a photo always returns to editing. */
  const select = (id: string) => { toEdit(); setSelectedId(id); };

  /** Edit the photo nearest to the frame on screen. */
  const editHere = () => {
    const { k, f } = locate(frames, shown);
    select(photos[f / frames[k] < 0.5 ? k : Math.min(k + 1, photos.length - 1)].id);
  };

  const toggle = useRef(() => {});
  toggle.current = () => (previewing && playing ? pause() : play());

  // Space bar plays and pauses, unless the user is typing or on a button.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.code !== "Space" || e.repeat) return;
      if ((e.target as HTMLElement).closest("input, textarea, select, button, [contenteditable]")) return;
      e.preventDefault();
      toggle.current();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => { if (photos.length < 2) toEdit(); }, [photos.length]);

  /** Dragging the playhead or the ruler: show that frame; playback pauses during the drag. */
  const scrub = (t: number, phase: "start" | "move" | "end") => {
    if (photos.length < 2) return;
    if (phase === "start") {
      resumeAfterScrub.current = previewing && playing;
      setPlaying(false);
      setView("preview");
    }
    frameRef.current = Math.min(lastFrame, Math.max(0, Math.floor(t * FPS)));
    setFrame(frameRef.current);
    if (phase === "end" && resumeAfterScrub.current) setPlaying(true);
  };

  /** Previous / next: jump between photos in the preview, or select them while editing. */
  const step = (dir: 1 | -1) => {
    const n = photos.length;
    if (!previewing) return select(photos[(index + dir + n) % n].id);
    const { k } = locate(frames, shown);
    seekFrame(startFrame(Math.min(n - 1, Math.max(0, k + dir))));
  };

  const reorder = (fromId: string, toId: string) =>
    setPhotos((old) => {
      const next = [...old];
      const from = next.findIndex((p) => p.id === fromId);
      const to = next.findIndex((p) => p.id === toId);
      if (from < 0 || to < 0) return old;
      next.splice(to, 0, ...next.splice(from, 1));
      return next;
    });

  async function generate(who: User) {
    setError("");
    setJob(null);
    setUploaded(0);
    setUploading(true);
    try {
      const { id, remaining: left } = await startRender(photos, who, setUploaded);
      setRemaining(left);
      setUploading(false);
      setJob({ status: "queued", progress: 0 });
      let current: Job = { status: "queued", progress: 0 };
      let misses = 0;
      while (current.status === "queued" || current.status === "rendering") {
        await new Promise((r) => setTimeout(r, 1500));
        try {
          current = await getJob(id);
          misses = 0;
        } catch (e) {
          if (++misses >= 5) throw e; // ride out a brief network blip
          continue;
        }
        setJob(current);
      }
      if (current.status === "error") setError(current.error ?? "Making the video failed. Please try again.");
      else { setResult(current); setShowResult(true); }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setJob(null);
      setUploading(false);
    }
  }

  const submitDetails = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    const who = { name: String(form.get("name")).trim(), email: String(form.get("email")).trim() };
    setUser(who);
    localStorage.setItem(USER_KEY, JSON.stringify(who));
    setAskDetails(false);
    generate(who);
  };

  const full = photos.length >= MAX_PHOTOS;
  const dropProps = {
    onDragOver: (e: DragEvent) => { e.preventDefault(); setDragOver(true); },
    onDragLeave: () => setDragOver(false),
    onDrop: (e: DragEvent) => { e.preventDefault(); setDragOver(false); add(e.dataTransfer.files); },
  };

  const picker = (big: boolean) => (
    <label className={["dropzone", big && "big", dragOver && "over", full && "disabled"].filter(Boolean).join(" ")}
      {...dropProps}>
      <input className="sr-only" type="file" accept={ACCEPT.join(",")} multiple disabled={full}
        onChange={(e) => { add(e.target.files); e.target.value = ""; }} />
      <Icon name="upload" />
      <strong>{full ? `${MAX_PHOTOS} photos added` : big ? "Drop your photos here" : "Add photos"}</strong>
      <small>{big ? `or click to browse · JPG, PNG or WebP · 2 to ${MAX_PHOTOS} photos` : "Drop or click · JPG, PNG, WebP"}</small>
    </label>
  );

  const setSpot = (patch: Partial<Spot>) => selected && update(selected.id, { spot: { ...selected.spot, ...patch } });

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand"><Logo /><span>PhotoNest</span></div>
        <div className="project">
          {photos.length ? `${photos.length} photos · ${fmt(total)}` : "New infinite zoom video"}
        </div>
        <div className="top-actions">
          {result && !busy && (
            <button className="btn" onClick={() => setShowResult(true)}><Icon name="film" />Last video</button>
          )}
          <button className="btn primary" disabled={photos.length < 2 || busy} onClick={() => setAskDetails(true)}
            title={photos.length < 2 ? "Add at least 2 photos" : undefined}>
            {busy ? <><span className="spinner" />{busyLabel}</> : <><Icon name="export" />Export</>}
          </button>
        </div>
        {busy && <div className="topbar-progress" style={{ width: `${progress * 100}%` }} />}
      </header>

      <div className="workspace">
        <aside className="panel side">
          <h2 className="panel-title">Media<small>{photos.length}/{MAX_PHOTOS}</small></h2>
          {picker(false)}
          {photos.length > 0 && (
            <ul className="thumbs">
              {photos.map((p, i) => (
                <li key={p.id} className={p.id === selected?.id ? "thumb active" : "thumb"}>
                  <button className="thumb-pick" aria-label={`Select photo ${i + 1}`} onClick={() => select(p.id)}>
                    <img src={p.url} alt="" draggable={false} />
                  </button>
                  <span className="thumb-num">{i + 1}</span>
                  <span className="thumb-dur">{p.seconds.toFixed(1)}s</span>
                  <button className="thumb-remove" aria-label={`Remove photo ${i + 1}`} onClick={() => removePhoto(p.id)}>
                    <Icon name="trash" />
                  </button>
                </li>
              ))}
            </ul>
          )}
          <p className="hint">
            {photos.length < 2
              ? "Add at least 2 photos. Each one hides inside the next, and the video ends on the last one."
              : "Drag clips in the timeline to change the order."}
          </p>
        </aside>

        <section className="canvas-area" aria-label="Editor">
          {selected ? (
            <>
              <div className="stage-wrap">
                {previewing
                  ? <Preview photos={photos} frame={shown} onReady={() => setLoaded(true)}
                      onClick={() => (playing ? pause() : play())} />
                  : <SpotEditor photo={selected} previous={previous} onChange={(s) => update(selected.id, { spot: s })} />}
              </div>
              <div className="stage-bar">
                <button className="icon-btn" aria-label="Previous photo" onClick={() => step(-1)}>
                  <Icon name="left" />
                </button>
                <button className="play-btn" aria-label={previewing && playing ? "Pause" : "Play preview"}
                  title={previewing && playing ? "Pause (Space)" : "Play preview (Space)"}
                  onClick={previewing && playing ? pause : play}>
                  <Icon name={previewing && playing ? "pause" : "play"} />
                </button>
                <button className="icon-btn" aria-label="Next photo" onClick={() => step(1)}>
                  <Icon name="right" />
                </button>
                <span>
                  {previewing
                    ? <><b>{playing ? "Playing" : shown >= lastFrame ? "Ended" : "Paused"}</b> · {fmt(shown / FPS)} / {fmt(totalFrames / FPS)}</>
                    : <><b>Photo {index + 1}</b> of {photos.length} · {fmt(shownFrom)}</>}
                </span>
                {previewing && (
                  <button className="btn small" onClick={editHere} title="Edit the photo on screen">
                    <Icon name="edit" />Edit
                  </button>
                )}
              </div>
            </>
          ) : picker(true)}
        </section>

        <aside className="panel inspector" aria-label="Settings">
          {selected ? (
            <>
              <h2 className="panel-title">Photo {index + 1}<small>starts at {fmt(shownFrom)}</small></h2>
              <Range label="Time on screen" value={selected.seconds} min={0.5} max={6} step={0.1}
                display={`${selected.seconds.toFixed(1)}s`} onChange={(seconds) => update(selected.id, { seconds })} />
              <p className="hint">
                {isLast
                  ? "The last photo: the video zooms out to it and holds it for this long, then ends."
                  : `Zooms out from this photo to photo ${index + 2} in this time.`}
              </p>
              <h3 className="group-title">Hidden photo</h3>
              {previous ? (
                <>
                  <p className="hint">Photo {index} hides inside this one. Drag it on the canvas or fine-tune it here.</p>
                  <Range label="Size" value={selected.spot.s} step={0.005} min={0.08}
                    max={Math.min(0.6, 1 - selected.spot.x, 1 - selected.spot.y)}
                    display={percent(selected.spot.s)} onChange={(s) => setSpot({ s })} />
                  <Range label="Horizontal" value={selected.spot.x} min={0} max={1 - selected.spot.s} step={0.005}
                    display={percent(selected.spot.x)} onChange={(x) => setSpot({ x })} />
                  <Range label="Vertical" value={selected.spot.y} min={0} max={1 - selected.spot.s} step={0.005}
                    display={percent(selected.spot.y)} onChange={(y) => setSpot({ y })} />
                </>
              ) : (
                <p className="hint">None. The video starts on this photo, so nothing hides inside it.</p>
              )}
              <div className="btn-row">
                <button className="btn" onClick={shuffle}><Icon name="shuffle" />Shuffle all</button>
                <button className="btn danger" onClick={() => removePhoto(selected.id)}><Icon name="trash" />Remove</button>
              </div>
            </>
          ) : (
            <div className="empty">
              <Icon name="image" />
              Add photos to start.<br />Select a photo to see its settings here.
            </div>
          )}
        </aside>
      </div>

      {selected && (
        <Timeline photos={photos} selectedId={selected.id} onSelect={select} onReorder={reorder}
          time={previewing ? shown / FPS : shownFrom} playing={previewing && playing} live={previewing} onScrub={scrub}
          onDuration={(id, seconds) => update(id, { seconds })} />
      )}

      {error && (
        <div className="toast" role="alert">
          <span>{error}</span>
          <button className="icon-btn" aria-label="Dismiss" onClick={() => setError("")}><Icon name="close" /></button>
        </div>
      )}

      {askDetails && (
        <div className="modal-backdrop" onClick={() => setAskDetails(false)}>
          <form className="modal details" aria-label="Your details" onSubmit={submitDetails}
            onClick={(e) => e.stopPropagation()}>
            <header>
              Make your video
              <button type="button" className="icon-btn" aria-label="Close" onClick={() => setAskDetails(false)}>
                <Icon name="close" />
              </button>
            </header>
            <label className="field">
              <span className="field-head">Name</span>
              <input className="input" name="name" defaultValue={user.name} required maxLength={60}
                autoComplete="name" autoFocus={!user.name} />
            </label>
            <label className="field">
              <span className="field-head">Email</span>
              <input className="input" name="email" type="email" defaultValue={user.email} required maxLength={254}
                autoComplete="email" />
            </label>
            <p className="hint">
              Each email can make {RENDERS_PER_DAY} videos a day. We keep your name, email and the first
              photo of each video so we can see who uses PhotoNest; the other photos are deleted after rendering
              and the video after 7 days. Ask us any time to delete your details.
            </p>
            <footer>
              <button type="button" className="btn" onClick={() => setAskDetails(false)}>Cancel</button>
              <button type="submit" className="btn primary" autoFocus={!!user.name}><Icon name="export" />Make video</button>
            </footer>
          </form>
        </div>
      )}

      {showResult && result?.video_url && (
        <div className="modal-backdrop" onClick={() => setShowResult(false)}>
          <div className="modal" role="dialog" aria-label="Your video" onClick={(e) => e.stopPropagation()}>
            <header>
              Your video is ready
              <button className="icon-btn" aria-label="Close" onClick={() => setShowResult(false)}><Icon name="close" /></button>
            </header>
            <video src={resolve(result.video_url)} controls autoPlay muted playsInline />
            <footer>
              {remaining !== null && (
                <span className="footnote">
                  {remaining ? `You can make ${remaining} more ${remaining === 1 ? "video" : "videos"} today.`
                    : "That was your last video for today."} The link works for 1 hour.
                </span>
              )}
              <button className="btn" onClick={() => setShowResult(false)}>Keep editing</button>
              <a className="btn primary" href={resolve(result.download_url ?? result.video_url)} download="photonest.mp4">
                <Icon name="download" />Download MP4
              </a>
            </footer>
          </div>
        </div>
      )}
    </div>
  );
}
