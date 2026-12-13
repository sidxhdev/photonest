export type Spot = { x: number; y: number; s: number };
export type Photo = { id: string; file: File; url: string; spot: Spot; seconds: number };
export type User = { name: string; email: string };
export type Job = {
  status: "uploading" | "queued" | "rendering" | "done" | "error";
  progress: number;
  error?: string;
  video_url?: string;
  download_url?: string;
};
type Upload = { url: string; fields: Record<string, string> };

/** Where the API lives. Empty in local development: Vite proxies /api to the backend on port 8000. */
const API = ((url: string) => (url && !/^https?:\/\//.test(url) ? `https://${url}` : url))( // "x.sslip.io" works too
  (import.meta.env.VITE_API_URL ?? "").trim().replace(/\/+$/, ""));
/** Local links are relative to the API; S3 links are full URLs. */
export const resolve = (url: string) => (url.startsWith("/") ? API + url : url);

const OFFLINE = "Can't reach the PhotoNest server. Check your connection and try again.";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(API + path, init);
  } catch {
    throw new Error(OFFLINE);
  }
  if (!res.ok) {
    const detail = (await res.json().catch(() => null))?.detail;
    // The dev proxy answers 5xx with no JSON body when the backend is down.
    throw new Error(typeof detail === "string" ? detail : res.status >= 500 ? OFFLINE : res.statusText);
  }
  return res.json();
}

const post = <T>(path: string, body?: unknown) =>
  request<T>(path, {
    method: "POST",
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });

/** Upload one photo straight to storage with a signed form, reporting bytes sent. */
function uploadFile(target: Upload, file: File, onProgress: (sent: number) => void) {
  return new Promise<void>((resolveUpload, reject) => {
    const form = new FormData();
    Object.entries(target.fields).forEach(([k, v]) => form.append(k, v));
    form.append("file", file); // must come last for S3
    const xhr = new XMLHttpRequest();
    xhr.open("POST", resolve(target.url));
    xhr.upload.onprogress = (e) => onProgress(e.loaded);
    xhr.onload = () => (xhr.status >= 200 && xhr.status < 300
      ? resolveUpload()
      : reject(new Error("A photo failed to upload. It may be too large (20 MB max). Please try again.")));
    xhr.onerror = () => reject(new Error(OFFLINE));
    xhr.send(form);
  });
}

/**
 * Create the render, upload every photo, then queue it.
 * Returns the job id and how many videos this email has left today.
 */
export async function startRender(photos: Photo[], user: User, onUpload: (fraction: number) => void) {
  const { id, uploads } = await post<{ id: string; uploads: Upload[] }>("/api/renders", {
    name: user.name,
    email: user.email,
    photos: photos.map((p) => ({ content_type: p.file.type, size: p.file.size })),
    spots: photos.map((p) => p.spot),
    seconds: photos.map((p) => p.seconds),
  });
  const total = photos.reduce((sum, p) => sum + p.file.size, 0);
  const sent = photos.map(() => 0);
  const report = () => onUpload(Math.min(1, sent.reduce((a, b) => a + b, 0) / total));
  let next = 0;
  const lane = async () => { // three uploads at a time
    while (next < photos.length) {
      const i = next++;
      await uploadFile(uploads[i], photos[i].file, (bytes) => { sent[i] = bytes; report(); });
      sent[i] = photos[i].file.size;
      report();
    }
  };
  await Promise.all([lane(), lane(), lane()]);
  const { remaining } = await post<{ remaining: number }>(`/api/renders/${id}/start`);
  return { id, remaining };
}

export const getJob = (id: string) => request<Job>(`/api/renders/${id}`);

// ---------- Admin: the /user page ----------

export type AdminRender = { id: string; created_at: number; photos: number; seconds: number; first_photo_url: string };
export type AdminUser = {
  email: string;
  name: string;
  first_seen: number;
  last_seen: number;
  videos: number;
  renders: AdminRender[];
};

const auth = (key: string) => ({ Authorization: `Bearer ${key}` });

export const listUsers = (key: string) =>
  request<{ users: AdminUser[] }>("/api/admin/users", { headers: auth(key) }).then((r) => r.users);

export const deleteUser = (key: string, email: string) =>
  request<{ deleted: number }>(`/api/admin/users?${new URLSearchParams({ email })}`, {
    method: "DELETE",
    headers: auth(key),
  });
