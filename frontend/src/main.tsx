import { useState, useEffect, useRef } from "react";
import { createRoot } from "react-dom/client";
import {
  Layers,
  Inbox,
  History,
  Plus,
  LogOut,
  ArrowRight,
  Search,
  RefreshCw,
  Clock3,
  Files,
  ClipboardCheck,
  Timer,
  ChevronRight,
  UploadCloud,
  X,
  ShieldCheck,
} from "lucide-react";
import "@fontsource-variable/inter";
import "@fontsource-variable/manrope";
import "./style.css";
import { connect, encode, type Api } from "./api";
import { stage, checkFiles, type Row } from "./domain";
import { Review } from "./review";
const brand = (
  <div className="brand">
    <Layers />
    ClaimIQ
  </div>
);
type Queue = { rows: Row[]; counts: number[]; average: number | string | null };
const stages = [
  "All claims",
  "Awaiting review",
  "In progress",
  "Reviewed",
  "Failed",
];
const duration = (s: number) =>
  s < 60
    ? Math.round(s) + "s"
    : s < 3600
      ? Math.floor(s / 60) + "m"
      : Math.floor(s / 3600) + "h " + Math.floor((s % 3600) / 60) + "m";
function App() {
  const [session, set] = useState<{ api: Api; user: string; rows: Queue }>(),
    [error, err] = useState(""),
    [busy, wait] = useState(false);
  function logout() {
    set(undefined);
    err("");
  }
  if (session) return <Workspace {...session} logout={logout} />;
  return (
    <main className="login">
      <section>
        {brand}
        <div>
          <small>STARR HEALTH &nbsp; / &nbsp; OPERATIONS</small>
          <h1>
            Claims review
            <br />
            workspace<span>.</span>
          </h1>
          <p>
            Review the evidence, check deductions and record your decision in
            one place.
          </p>
        </div>
        <aside>
          <ShieldCheck /> Authorized officers only
        </aside>
      </section>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          const f = new FormData(e.currentTarget),
            user = String(f.get("user")).trim();
          wait(true);
          err("");
          try {
            const api = connect(user, String(f.get("password")), logout);
            set({ api, user, rows: await api<Queue>("/queue") });
          } catch (e) {
            err((e as Error).message);
          } finally {
            wait(false);
          }
        }}
      >
        <small>OFFICER PORTAL</small>
        <h1>Sign in</h1>
        <p>Use your Starr Health officer account.</p>
        <label>
          Officer ID
          <input
            name="user"
            autoComplete="username"
            placeholder="Enter officer ID"
            required
          />
        </label>
        <label>
          Password
          <input
            name="password"
            type="password"
            autoComplete="current-password"
            required
          />
        </label>
        {error && <p role="alert">{error}</p>}
        <button disabled={busy}>
          {busy ? "Signing in…" : "Sign in"}
          <ArrowRight />
        </button>
      </form>
    </main>
  );
}
function Workspace({
  api,
  user,
  rows,
  logout,
}: {
  api: Api;
  user: string;
  rows: Queue;
  logout: () => void;
}) {
  const [data, update] = useState(rows),
    [filter, choose] = useState(0),
    [q, search] = useState(""),
    [job, select] = useState(""),
    [page, setPage] = useState(1),
    [source, setSource] = useState("all"),
    [order, setOrder] = useState("newest"),
    [error, err] = useState(""),
    [busy, wait] = useState(false),
    [upload, show] = useState(false);
  const serial = useRef(0);
  async function refresh() {
    const id = ++serial.current;
    try {
      const list = await api<Queue>(
        "/queue?" +
          new URLSearchParams({
            q: q.trim(),
            stage: String(filter),
            page: String(page),
            order,
            source,
          }),
      );
      if (id === serial.current) {
        update(list);
        setPage(
          Math.min(page, Math.max(1, Math.ceil(list.counts[filter] / 12))),
        );
        err("");
      }
    } catch (e) {
      if (id === serial.current) err((e as Error).message);
    }
  }
  useEffect(() => {
    if (job) return;
    const debounce = setTimeout(refresh, 200);
    const timer = setInterval(() => {
      if (!document.hidden) void refresh();
    }, 15000);
    return () => {
      serial.current++;
      clearTimeout(debounce);
      clearInterval(timer);
    };
  }, [filter, page, source, order, q, job]);
  function go(i: number) {
    choose(i);
    select("");
    setPage(1);
  }
  const { rows: visible, counts, average } = data;
  const avg = average === null ? "—" : duration(Number(average));
  const pages = Math.max(1, Math.ceil(counts[filter] / 12));
  return (
    <div className="shell">
      <nav>
        {brand}
        <small>STARR HEALTH</small>
        {[Files, Inbox, History].map((Icon, i) => {
          const k = [0, 1, 3][i];
          return (
            <button
              key={k}
              className={!job && filter === k ? "active" : ""}
              onClick={() => go(k)}
            >
              <Icon />
              {["Overview", "Review queue", "Reviewed"][i]}
              {i === 1 && <b>{counts[1]}</b>}
            </button>
          );
        })}
        <footer>
          <strong>{user}</strong>
          <button onClick={logout}>
            <LogOut />
            Sign out
          </button>
        </footer>
      </nav>
      <main className="content">
        {job ? (
          <Review
            key={job}
            api={api}
            job={job}
            user={user}
            back={() => {
              select("");
            }}
          />
        ) : (
          <>
            <header>
              <div>
                <small>CLAIMS OPERATIONS</small>
                <h1>
                  {filter === 1
                    ? "Review queue"
                    : filter === 3
                      ? "Reviewed claims"
                      : "Claims overview"}
                </h1>
              </div>
              <button
                onClick={() => {
                  err("");
                  show(true);
                }}
              >
                <Plus />
                New claim
              </button>
            </header>
            <div className="cards">
              {[Files, ClipboardCheck, Clock3, Timer].map((Icon, i) => (
                <section key={i}>
                  <Icon />
                  <span>
                    {
                      [
                        "Recent claims",
                        "Awaiting review",
                        "In progress",
                        "Avg. turnaround",
                      ][i]
                    }
                  </span>
                  <strong>{[...counts.slice(0, 3), avg][i]}</strong>
                </section>
              ))}
            </div>
            <p>
              {counts[0]} matching claims · Turnaround averages submission to
              officer review for reviewed claims.
            </p>
            <section className="panel">
              <header>
                <h2>Claim activity</h2>
                <aside>
                  <Search />
                  <input
                    aria-label="Find claim"
                    placeholder="Search claim ID"
                    value={q}
                    maxLength={128}
                    onChange={(e) => {
                      setPage(1);
                      search(e.target.value);
                    }}
                  />
                  <button
                    className="ghost"
                    aria-label="Refresh"
                    onClick={refresh}
                  >
                    <RefreshCw />
                  </button>
                </aside>
              </header>
              <div className="queue-tools">
                <label>
                  Source
                  <select
                    value={source}
                    onChange={(e) => {
                      setSource(e.target.value);
                      setPage(1);
                    }}
                  >
                    <option value="all">All sources</option>
                    <option value="manual">Officer upload</option>
                    <option value="eval">Evaluation</option>
                  </select>
                </label>
                <label>
                  Sort by
                  <select
                    value={order}
                    onChange={(e) => {
                      setOrder(e.target.value);
                      setPage(1);
                    }}
                  >
                    <option value="newest">Newest first</option>
                    <option value="oldest">Oldest first</option>
                    <option value="elapsed">Longest elapsed</option>
                  </select>
                </label>
                <button
                  className="ghost"
                  onClick={() => {
                    go(0);
                    search("");
                    setSource("all");
                    setOrder("newest");
                  }}
                >
                  Reset filters
                </button>
              </div>
              <div className="tabs">
                {stages.map((s, i) => (
                  <button
                    key={s}
                    className={i === filter ? "on" : ""}
                    onClick={() => go(i)}
                  >
                    {s} <b>{counts[i]}</b>
                  </button>
                ))}
              </div>
              {error && !upload && <p role="alert">{error}</p>}
              <div className="scroll">
                <table>
                  <thead>
                    <tr>
                      {[
                        "Claim ID",
                        "Received · IST",
                        "Source",
                        "Status",
                        "Recommendation",
                        "Elapsed",
                        "",
                      ].map((s) => (
                        <th key={s}>{s}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {visible.map((r) => (
                      <tr key={r.job} onClick={() => select(r.job)}>
                        <td>
                          <button className="link">{r.claim_id}</button>
                        </td>
                        <td>
                          {new Date(r.created_at).toLocaleString("en-IN", {
                            timeZone: "Asia/Kolkata",
                            day: "numeric",
                            month: "short",
                            hour: "2-digit",
                            minute: "2-digit",
                          })}
                        </td>
                        <td>{r.source}</td>
                        <td>
                          <span
                            className={"badge s" + stages.indexOf(stage(r))}
                          >
                            {stage(r)}
                          </span>
                        </td>
                        <td>{r.decision || "—"}</td>
                        <td>{duration(Number(r.seconds))}</td>
                        <td>
                          <ChevronRight />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {!visible.length && <center>No claims match this view.</center>}
              {pages > 1 && (
                <div className="queue-tools">
                  <button
                    disabled={page <= 1}
                    onClick={() => setPage(page - 1)}
                  >
                    Previous
                  </button>
                  <span aria-live="polite">
                    Page {page} of {pages}
                  </span>
                  <button
                    disabled={page >= pages}
                    onClick={() => setPage(page + 1)}
                  >
                    Next
                  </button>
                </div>
              )}
            </section>
          </>
        )}
        {upload && (
          <dialog
            ref={(d) => {
              if (d && !d.open) d.showModal();
            }}
            onCancel={(e) => {
              e.preventDefault();
              if (!busy) show(false);
            }}
          >
            <form
              onSubmit={async (e) => {
                e.preventDefault();
                const f = new FormData(e.currentTarget),
                  files = f.getAll("files") as File[];
                wait(true);
                err("");
                try {
                  checkFiles(files);
                  const { job } = await api<{ job: string }>("", {
                    claim_id: String(f.get("claim")).trim(),
                    policy_number: String(f.get("policy")).trim(),
                    network: f.has("network"),
                    files: await Promise.all(files.map(encode)),
                  });
                  show(false);
                  select(job);
                } catch (e) {
                  err((e as Error).message);
                } finally {
                  wait(false);
                }
              }}
            >
              <header>
                <h2>New claim</h2>
                <button
                  type="button"
                  className="ghost"
                  aria-label="Close"
                  disabled={busy}
                  onClick={() => show(false)}
                >
                  <X />
                </button>
              </header>
              <label>
                Claim ID
                <input name="claim" required />
              </label>
              <label>
                Policy number
                <input name="policy" required />
              </label>
              <label>
                <input type="checkbox" name="network" /> Network hospital
              </label>
              <label>
                Evidence · PDF, JPEG or PNG
                <input
                  type="file"
                  name="files"
                  accept=".pdf,.jpg,.jpeg,.png"
                  multiple
                  required
                />
              </label>
              <p>Up to 64 files · 20 MiB each · 80 MiB total</p>
              {error && <p role="alert">{error}</p>}
              <button disabled={busy}>
                <UploadCloud />
                {busy ? "Uploading…" : "Upload and analyse"}
              </button>
            </form>
          </dialog>
        )}
      </main>
    </div>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
