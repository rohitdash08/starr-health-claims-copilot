import { Refresh } from "./Refresh";
import { Batch } from "./Batch";
import { useState, useEffect, useRef } from "react";
import { createRoot } from "react-dom/client";
import {
  Layers,
  ListChecks,
  CircleAlert,
  Activity,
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
import { rupees, stage, checkFiles, type Row } from "./domain";
import { Review } from "./review";
const brand = (
  <div className="brand">
    <Layers />
    ClaimIQ
  </div>
);
type Queue = {
  operator?:boolean;
  flagged: number;
  queries: number;
  rows: Row[];
  counts: number[];
  average: number | string | null;
};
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
  const [restoring, restore] = useState(true);
  useEffect(() => {
    let active = true;
    const api = connect("", "", () => {});
    void (async () => {
      try {
        const {user} = await api<{user:string|null}>("/session");
        if (user && active) {
          const rows = await api<Queue>("/queue");
          if (active) set({user, rows, api:connect("", "", logout)});
        }
      } catch {
        if (active) err("Session unavailable. Please sign in again.");
      } finally {
        if (active) restore(false);
      }
    })();
    return () => {active=false;};
  }, []);
  const [samples, enableSamples] = useState(false);
  useEffect(() => {
    void fetch("/desk/capabilities", { cache: "no-store" })
      .then((r) => r.json())
      .then((data) => enableSamples(data.samples === true))
      .catch(() => enableSamples(false));
  }, []);
  async function enterDemo() {
    wait(true);
    err("");
    try {
      const api = connect("sample-viewer", "", logout);
      set({ api, user: "sample-viewer", rows: await api<Queue>("/queue") });
    } catch {
      err("Sample workspace unavailable. Please retry.");
    } finally {
      wait(false);
    }
  }
  function logout() {
    set(undefined);
    err("");
  }
  async function signOut() {
    if (session && session.user !== "sample-viewer") {
      try { await session.api("/logout", {}); }
      catch { window.alert("Sign out failed. Retry before leaving this device."); return; }
    }
    logout();
  }
  if (restoring) return <main role="status">Opening ClaimIQ…</main>;
  if (session) return <Workspace {...session} logout={signOut} />;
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
            await connect(user, String(f.get("password")), logout)("/session", {});
            const api = connect("", "", logout);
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
        {samples && (
          <div className="entry">
            <small>EXPLORE CLAIMIQ</small>
            <p>
              Browse synthetic claims, verify document evidence and ask about a
              recommendation. Read-only access.
            </p>
            <button
              className="ghost"
              type="button"
              disabled={busy}
              onClick={enterDemo}
            >
              Explore challenge claims <ArrowRight />
            </button>
          </div>
        )}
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
  const [selection, pick] = useState<Record<string, number>>({});
  const [batch, setBatch] = useState(false);
  const demo = user === "sample-viewer";
  const [data, update] = useState(rows),
    [filter, choose] = useState(0),
    [q, search] = useState(""),
    [job, select] = useState(""),
    [page, setPage] = useState(1),
    [source, setSource] = useState(demo ? "sample" : "all"),
    [order, setOrder] = useState("newest"),
    [error, err] = useState(""),
    [busy, wait] = useState(false),
    [filesSelected, chooseFiles] = useState<File[]>([]),
    [updated, stamp] = useState(() => new Date()),
    [opening, open] = useState(false),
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
        stamp(new Date());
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
    if (job || upload) return;
    const debounce = setTimeout(refresh, 200);
    const timer = setInterval(() => {
      if (!document.hidden) void refresh();
    }, 15000);
    return () => {
      serial.current++;
      clearTimeout(debounce);
      clearInterval(timer);
    };
  }, [filter, page, source, order, q, job, upload]);
  async function oldest() {
    open(true);
    err("");
    try {
      const result = await api<Queue>(
        "/queue?" +
          new URLSearchParams({
            q: q.trim(),
            stage: "1",
            page: "1",
            order: "oldest",
            source,
          }),
      );
      if (result.rows.length) select(result.rows[0].job);
      else {
        go(1);
        err("No matching claims remain for review.");
      }
    } catch (e) {
      err((e as Error).message);
    } finally {
      open(false);
    }
  }
  function go(i: number) {
    choose(i);
    select("");
    setPage(1);
  }
  const { rows: visible, counts, average } = data;
  const selectedRows = visible.filter((r) => r.job in selection);
  useEffect(()=>pick({}),[page,filter,q,source,order]);
  const avg = average === null ? "—" : duration(Number(average));
  const pages = Math.max(1, Math.ceil(counts[filter] / 12));
  return (
    <div className="shell">
      <nav>
        {brand}
        <small>STARR HEALTH</small>
        {[Files, Inbox, History, Activity, CircleAlert].map((Icon, i) => {
          const k = [0, 1, 3, 2, 4][i];
          return (
            <button
              key={k}
              className={!job && filter === k ? "active" : ""}
              onClick={() => go(k)}
            >
              <Icon />
              {
                [
                  "Overview",
                  "Review queue",
                  "Reviewed",
                  "Processing",
                  "Failed",
                ][i]
              }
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
                      : filter === 2
                        ? "Processing"
                        : filter === 4
                          ? "Failed claims"
                          : "Claims overview"}
                </h1>
              </div>
              {demo ? (
                <span className="badge s3">Challenge dataset · Read only</span>
              ) : (
                <div className="entry-actions">
                  <button className="ghost" onClick={() => setBatch(true)}>
                    Import dataset
                  </button>
                  <button
                    onClick={() => {
                      err("");
                      chooseFiles([]);
                      show(true);
                    }}
                  >
                    <Plus />
                    New claim
                  </button>
                </div>
              )}
            </header>
            <div className="cards">
              {[Files, ClipboardCheck, Clock3, Timer].map((Icon, i) => (
                <section key={i}>
                  <Icon />
                  <span>
                    {
                      [
                        "Total claims",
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
            <section className="pulse panel">
              <div>
                <header>
                  <b>Review progress</b>
                  <span>
                    {counts[3]} of {counts[0]} reviewed
                  </span>
                </header>
                <div className="distribution" aria-hidden="true">
                  {[3, 1, 2, 4].map((k) => (
                    <span
                      key={k}
                      style={{
                        width: (100 * counts[k]) / Math.max(counts[0], 1) + "%",
                      }}
                    />
                  ))}
                </div>
                <div className="legend">
                  {[3, 1, 2, 4].map((k) => (
                    <button
                      key={k}
                      aria-pressed={filter === k}
                      onClick={() => go(k)}
                    >
                      {stages[k]} · {counts[k]}
                    </button>
                  ))}
                </div>
              </div>
              <button disabled={opening || !counts[1]} onClick={oldest}>
                <ListChecks />
                {opening ? "Opening…" : "Review oldest"}
              </button>
            </section>
            <div className="insights">
              <b>{data.flagged ?? 0} flagged</b>
              <span>{data.queries ?? 0} recommendations for clarification</span>
              <span>Flags require verification before a decision.</span>
            </div>
            <div className="sync">
              <p>
                Metrics reflect search and source filters. Turnaround ends at
                officer review.
              </p>
              <p>
                {error ? "Last successful update" : "Updated"}{" "}
                {updated.toLocaleTimeString("en-IN", {
                  timeZone: "Asia/Kolkata",
                })}{" "}
                IST
              </p>
            </div>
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
                    disabled={demo}
                    value={source}
                    onChange={(e) => {
                      setSource(e.target.value);
                      setPage(1);
                    }}
                  >
                    <option value="sample">Challenge dataset</option>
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
                    setSource(demo ? "sample" : "all");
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
              {!demo && (
                <Refresh
                  api={api}
                  labels={selectedRows.map((r) => r.claim_id)}
                  jobs={Object.fromEntries(
                    selectedRows.map((r) => [r.job, selection[r.job]]),
                  )}
                  done={() => {
                    pick({});
                    void refresh();
                  }}
                />
              )}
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
                        "Suggested ₹",
                        "Checks",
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
                          {!demo &&
                            r.status === "ready" &&
                            !r.reviewed_at &&
                            (r.source === "manual" ||
                              (data.operator && r.source === "sample")) && (
                              <input
                                type="checkbox"
                                aria-label={"Select " + r.claim_id}
                                checked={r.job in selection}
                                onClick={(e) => e.stopPropagation()}
                                onChange={(e) => {
                                  const next = { ...selection };
                                  if (e.target.checked)
                                    next[r.job] = r.revision ?? 0;
                                  else delete next[r.job];
                                  pick(next);
                                }}
                              />
                            )}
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
                        <td>
                          {r.source === "sample" ? "Challenge" : r.source}
                        </td>
                        <td>
                          <span
                            className={"badge s" + stages.indexOf(stage(r))}
                          >
                            {stage(r)}
                          </span>
                        </td>
                        <td>
                          {r.eligible_in_full ? (
                            <>
                              <strong>Approve</strong>
                              <br />
                              Eligible amount · §5.1
                            </>
                          ) : (
                            r.decision || "—"
                          )}
                        </td>
                        <td>{r.payable != null ? rupees(r.payable) : "—"}</td>
                        <td>
                          {r.flags?.length ? (
                            <span className="badge s1">
                              {r.flags.length} flagged
                            </span>
                          ) : r.status === "ready" ? (
                            "No flags"
                          ) : (
                            "—"
                          )}
                        </td>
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
        {batch && !demo && (
          <Batch
            api={api}
            close={() => {
              setBatch(false);
              void refresh();
            }}
          />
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
                  onChange={(e) =>
                    chooseFiles(Array.from(e.target.files ?? []))
                  }
                  accept=".pdf,.jpg,.jpeg,.png"
                  multiple
                  required
                />
              </label>
              {filesSelected.length > 0 && (
                <details className="manifest" open>
                  <summary>
                    {filesSelected.length} files ·{" "}
                    {(
                      filesSelected.reduce((n, f) => n + f.size, 0) / 1048576
                    ).toFixed(2)}{" "}
                    MiB
                  </summary>
                  {filesSelected.map((f, n) => (
                    <p key={n}>
                      {n + 1}. {f.name}
                    </p>
                  ))}
                </details>
              )}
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
