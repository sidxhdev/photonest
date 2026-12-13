export type Spot = { x: number; y: number; s: number };
export type Photo = { id: string; file: File; url: string; spot: Spot; seconds: number };
export type Caption = { id: string; text: string; x: number; y: number; size: number; start: number; end: number | null };
export type Job = { status: "queued" | "rendering" | "done" | "error"; progress: number; error?: string };

async function json<T>(res: Response): Promise<T> {
  if (!res.ok) throw new Error((await res.json().catch(() => null))?.detail ?? res.statusText);
  return res.json();
}

export async function startRender(
  photos: Photo[],
  texts: Caption[],
  music: File | null,
) {
  const body = new FormData();
  photos.forEach((p) => body.append("photos", p.file));
  body.append("settings", JSON.stringify({ texts: texts.filter((t) => t.text.trim()), spots: photos.map((p) => p.spot), seconds: photos.map((p) => p.seconds) }));
  if (music) body.append("music", music);
  return json<{ id: string }>(await fetch("/api/renders", { method: "POST", body }));
}

export const getJob = async (id: string) => json<Job>(await fetch(`/api/renders/${id}`));
