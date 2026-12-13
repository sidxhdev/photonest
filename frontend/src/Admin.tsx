import { FormEvent, useEffect, useMemo, useState } from "react";
import { AdminUser, deleteUser, listUsers, resolve } from "./api";
import Icon, { Logo } from "./icons";

const KEY = "photonest:admin"; // sessionStorage: forgotten when the tab closes

const when = (seconds: number) =>
  new Date(seconds * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

/** Spreadsheet-safe CSV cell: quoted, and never starting with a formula character. */
function cell(value: string | number) {
  let text = String(value);
  if (/^[=+\-@\t\r]/.test(text)) text = "'" + text;
  return `"${text.replace(/"/g, '""')}"`;
}

function downloadCsv(users: AdminUser[]) {
  const rows = [["Name", "Email", "Videos", "First seen", "Last seen"]];
  users.forEach((u) => rows.push([u.name, u.email, String(u.videos), when(u.first_seen), when(u.last_seen)]));
  const blob = new Blob([rows.map((r) => r.map(cell).join(",")).join("\r\n")], { type: "text/csv" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `photonest-users-${new Date().toISOString().slice(0, 10)}.csv`;
  a.click();
  URL.revokeObjectURL(a.href);
}

export default function Admin() {
  const [key, setKey] = useState(() => sessionStorage.getItem(KEY) ?? "");
  const [users, setUsers] = useState<AdminUser[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [search, setSearch] = useState("");
  const [open, setOpen] = useState<string | null>(null);

  const load = async (withKey = key) => {
    setLoading(true);
    setError("");
    try {
      setUsers(await listUsers(withKey));
      sessionStorage.setItem(KEY, withKey);
      setKey(withKey);
    } catch (e) {
      setError((e as Error).message);
      if (/key/i.test((e as Error).message)) lock();
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    document.title = "Users · PhotoNest";
    if (key) load(key);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const lock = () => {
    sessionStorage.removeItem(KEY);
    setKey("");
    setUsers(null);
  };

  const unlock = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const value = String(new FormData(e.currentTarget).get("key") ?? "").trim();
    if (value) load(value);
  };

  const remove = async (user: AdminUser) => {
    if (!confirm(`Delete ${user.name} (${user.email}) and their ${user.renders.length} saved photo(s)? This can't be undone.`)) return;
    try {
      await deleteUser(key, user.email);
      setUsers((list) => list?.filter((u) => u.email !== user.email) ?? null);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const shown = useMemo(() => {
    const q = search.trim().toLowerCase();
    return (users ?? []).filter((u) => !q || u.name.toLowerCase().includes(q) || u.email.includes(q));
  }, [users, search]);
  const totalVideos = (users ?? []).reduce((sum, u) => sum + u.videos, 0);

  if (!users) {
    return (
      <div className="admin-lock">
        <form className="modal details" onSubmit={unlock}>
          <header><div className="brand"><Logo /><span>PhotoNest users</span></div></header>
          <label className="field">
            <span className="field-head">Admin key</span>
            <input className="input" name="key" type="password" autoComplete="current-password" autoFocus required
              defaultValue={key} />
          </label>
          {error && <p className="admin-error">{error}</p>}
          <footer>
            <a className="btn" href="/">Back to editor</a>
            <button className="btn primary" type="submit" disabled={loading}>{loading ? "Checking…" : "Open"}</button>
          </footer>
        </form>
      </div>
    );
  }

  return (
    <div className="admin">
      <header className="topbar">
        <div className="brand"><Logo /><span>Users</span></div>
        <span className="admin-stats">{users.length} people · {totalVideos} videos</span>
        <div className="top-actions">
          <button className="btn" onClick={() => load()} disabled={loading}>{loading ? "Loading…" : "Refresh"}</button>
          <button className="btn" onClick={() => downloadCsv(shown)} disabled={!shown.length}>
            <Icon name="download" />CSV
          </button>
          <button className="btn" onClick={lock}>Lock</button>
        </div>
      </header>

      <main className="panel admin-body">
        <input className="input admin-search" type="search" placeholder="Search by name or email"
          value={search} onChange={(e) => setSearch(e.target.value)} />
        {error && <p className="admin-error">{error}</p>}
        {!shown.length && <p className="hint">{users.length ? "No one matches that search." : "No one has made a video yet."}</p>}
        <ul className="admin-list">
          {shown.map((u) => (
            <li key={u.email} className="admin-user">
              <button className="admin-row" onClick={() => setOpen(open === u.email ? null : u.email)}
                aria-expanded={open === u.email}>
                {u.renders[0]
                  ? <img src={resolve(u.renders[0].first_photo_url)} alt="" loading="lazy" />
                  : <span className="admin-noimg"><Icon name="image" /></span>}
                <span className="admin-who">
                  <strong>{u.name}</strong>
                  <span>{u.email}</span>
                </span>
                <span className="admin-meta">
                  <strong>{u.videos} video{u.videos === 1 ? "" : "s"}</strong>
                  <span>Last {when(u.last_seen)}</span>
                </span>
              </button>
              {open === u.email && (
                <div className="admin-detail">
                  <p className="hint">First video {when(u.first_seen)}. First photo of each video:</p>
                  <div className="admin-photos">
                    {u.renders.map((r) => (
                      <a key={r.id} href={resolve(r.first_photo_url)} target="_blank" rel="noreferrer">
                        <img src={resolve(r.first_photo_url)} alt="" loading="lazy" />
                        <span>{when(r.created_at)} · {r.photos} photos · {r.seconds}s</span>
                      </a>
                    ))}
                  </div>
                  <button className="btn danger small" onClick={() => remove(u)}>
                    <Icon name="trash" />Delete this person
                  </button>
                </div>
              )}
            </li>
          ))}
        </ul>
      </main>
    </div>
  );
}
