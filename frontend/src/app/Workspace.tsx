import { Performance } from "../features/dashboard/Performance";
import { lazy, useEffect, useState, useRef } from "react";
import {
  LayoutDashboard,
  List,
  Flag,
  Clock,
  CheckCircle,
  AlertTriangle,
  ClipboardCheck,
  Menu,
  LogOut,
  RefreshCw,
} from "lucide-react";
import { Boundary, brand, IconButton, Alert, Loading } from "../components/ui";
import type { Api } from "../services/api";
import {
  defaults,
  query,
  stages,
  type Filters,
  type Queue,
} from "../features/claims/queue";
import { jobFromHash, readable, maySelect } from "../features/claims/domain";
const Review = lazy(() =>
  import("../features/claim-review/Review").then((m) => ({
    default: m.Review,
  })),
);
const Batch = lazy(() =>
  import("../features/claim-intake/Batch").then((m) => ({ default: m.Batch })),
);
const Refresh = lazy(() =>
  import("../features/reassessment/Refresh").then((m) => ({
    default: m.Refresh,
  })),
);
const Intake = lazy(() => import("../features/claim-intake/Intake"));
const Overview = lazy(() => import("../features/dashboard/Overview"));
const QueueTable = lazy(() => import("../features/claims/QueueTable"));
const links = [
  ["Claims queue", List, {}],
  ["Officer review", ClipboardCheck, { stage: 1 }],
  ["Flagged", Flag, { scope: "flags" }],
  ["Processing", Clock, { stage: 2 }],
  ["Reviewed", CheckCircle, { stage: 3 }],
  ["Failures", AlertTriangle, { stage: 4 }],
] as const;
export default function Workspace({
  api,
  user,
  logout,
}: {
  api: Api;
  user: string;
  logout: () => void;
}) {
  const demo = user === "sample-viewer",
    base = demo ? "/sample" : "/desk";
  const [hash, route] = useState(location.hash),
    [filters, set] = useState(defaults(demo)),
    [compact, collapse] = useState(false),
    [dialog, show] = useState(""),
    [epochs, remember] = useState<Record<string, number>>({}),
    [selection, select] = useState<Record<string, number>>({}),
    [tick, refresh] = useState(0),
    [error, fail] = useState(""),
    [data, save] = useState<Queue>(),
    [key, loaded] = useState(""),
    [opening, wait] = useState(false);
  const [hidden, setHidden] = useState([
    "Hospital",
    "Policy",
    "Source",
    "Elapsed",
  ]);
  const scroll = useRef<HTMLDivElement>(null),
    position = useRef(0);
  const job = jobFromHash(hash),
    queue = hash === "#" + base + "/queue",
    url = query(queue ? filters : defaults(demo));
  const reload = () => refresh((n) => n + 1);
  useEffect(() => {
    const update = () => {
      route(location.hash);
      show("");
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", update);
    return () => window.removeEventListener("hashchange", update);
  }, []);
  useEffect(() => {
    if (job || dialog) return;
    const controller = new AbortController(),
      signal = controller.signal;
    let timer: number;
    async function fetchQueue() {
      if (document.hidden) {
        timer = window.setTimeout(fetchQueue, 15000);
        return;
      }
      try {
        const result = await api<Queue>(url, undefined, false, { signal });
        if (signal.aborted) return;
        save(result);
        loaded(url);
        fail("");
        if (queue && filters.page > 1 && !result.rows.length)
          set((f) => ({
            ...f,
            page: Math.max(1, Math.ceil(result.counts[f.stage] / 12)),
          }));
      } catch (e) {
        if (!signal.aborted) fail((e as Error).message);
      }
      if (!signal.aborted) timer = window.setTimeout(fetchQueue, 15000);
    }
    fail("");
    timer = window.setTimeout(fetchQueue, filters.q && queue ? 250 : 0);
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [api, url, job, dialog, tick, queue]);
  function change(patch: Partial<Filters>) {
    set({ ...filters, page: 1, ...patch });
    select({});
    position.current = 0;
    if (scroll.current) scroll.current.scrollTop = 0;
  }
  function go(patch: Partial<Filters>) {
    change({ ...defaults(demo), ...patch });
    location.hash = base + "/queue";
  }
  function open(id: string) {
    position.current = scroll.current?.scrollTop || 0;
    location.hash = base + "/" + id;
  }
  async function oldest() {
    wait(true);
    try {
      const list = await api<Queue>(
        query({ ...filters, stage: 1, page: 1, order: "oldest" }),
      );
      if (location.hash === hash && list.rows.length) open(list.rows[0].job);
      else reload();
    } catch (e) {
      fail((e as Error).message);
    } finally {
      wait(false);
    }
  }
  const profile = demo
    ? ["Sample workspace", "Read only"]
    : (data?.profile ?? [user, "Claims officer"]);
  const rows = data?.rows ?? [],
    selected = rows.filter(
      (r) =>
        r.job in selection &&
        epochs[r.job] === r.ownership &&
        maySelect(r, demo, data?.operator),
    );
  const count = data?.counts[filters.stage] ?? 0,
    pages = Math.max(1, Math.ceil(count / 12));
  function picker(
    name: string,
    k: "owner" | "source" | "decision" | "order" | "scope" | "stage",
    options: Record<string, string>,
  ) {
    return (
      <select
        aria-label={name}
        value={filters[k]}
        onChange={(e) =>
          change({
            [k]: k === "stage" ? Number(e.target.value) : e.target.value,
          })
        }
      >
        {Object.entries(options).map(([v, label]) => (
          <option key={v} value={v}>
            {label}
          </option>
        ))}
      </select>
    );
  }
  return (
    <div className={"desk" + (compact ? " compact" : "")}>
      <nav aria-label="Workspace">
        <header>
          {brand}
          <IconButton
            label="Toggle navigation"
            aria-expanded={!compact}
            onClick={() => collapse(!compact)}
          >
            <Menu />
          </IconButton>
        </header>
        <button
          title="Overview"
          aria-label="Overview"
          className={!job && !queue ? "active" : ""}
          onClick={() => (location.hash = base)}
        >
          <LayoutDashboard />
          <span>Overview</span>
        </button>
        <small>CLAIMS</small>
        {links.map(([title, Icon, target], index) => (
          <button
            title={title}
            aria-label={title}
            key={title}
            className={
              queue &&
              (filters.scope === "flags"
                ? 2
                : [0, 1, 3, 4, 5][filters.stage]) === index
                ? "active"
                : ""
            }
            onClick={() => go(target)}
          >
            <Icon />
            <span>{title}</span>
          </button>
        ))}
        <div
          className="profile"
          title={profile.join(" · ")}
          aria-label={profile.join(" · ")}
        >
          <div className="initials" aria-hidden="true">
            {profile[0]
              .split(/\s+/)
              .slice(0, 2)
              .map((part) => part[0])
              .join("")
              .toUpperCase()}
          </div>
          <div className="identity">
            <b>{profile[0]}</b>
            <span>{profile[1]}</span>
          </div>
        </div>
        <button
          title={demo ? "Exit sample" : "Sign out"}
          aria-label={demo ? "Exit sample" : "Sign out"}
          onClick={logout}
        >
          <LogOut />
          <span>{demo ? "Exit sample" : "Sign out"}</span>
        </button>
      </nav>
      <main>
        {job && (
          <Boundary key={job} title="Opening claim">
            <Review
              {...{ api, user, job }}
              invalidate={() => {
                loaded("");
                select({});
                reload();
              }}
              back={() => (location.hash = base + "/queue")}
            />
          </Boundary>
        )}
        <div hidden={!!job}>
          <header className="desk-title">
            <h1>{queue ? "Claims queue" : "Operations overview"}</h1>
            <IconButton label="Refresh workspace" onClick={reload}>
              <RefreshCw />
            </IconButton>
            {!demo && (
              <>
                <button className="ghost" onClick={() => show("batch")}>
                  Import dataset
                </button>
                <button onClick={() => show("new")}>New claim</button>
              </>
            )}
            {demo && <span className="badge">Synthetic · Read only</span>}
          </header>
          {error && (
            <Alert>
              {error} <button onClick={reload}>Retry</button>
            </Alert>
          )}
          {!job && !demo && !queue && key === url && data && (
            <Performance key={tick} api={api} data={data} />
          )}
          {queue && (
            <div className="filters">
              <input
                type="search"
                aria-label="Search claims"
                placeholder="Search claim ID"
                value={filters.q}
                maxLength={128}
                onChange={(e) => change({ q: e.target.value })}
              />
              {!demo &&
                picker("Ownership", "owner", {
                  all: "All officers",
                  mine: "My claims",
                  free: "Unassigned",
                })}
              {picker("Status", "stage", Object.fromEntries(stages.entries()))}
              {!demo &&
                picker("Source", "source", {
                  all: "All sources",
                  manual: "Officer upload",
                  eval: "Evaluation",
                  sample: "Challenge dataset",
                })}
              {picker(
                "Recommendation",
                "decision",
                Object.fromEntries(
                  ["all", "approve", "partial", "reject", "query"].map((x) => [
                    x,
                    x === "all" ? "All recommendations" : readable(x),
                  ]),
                ),
              )}
              {picker("Verification", "scope", {
                all: "All checks",
                flags: "Fraud flags",
                checks: "Outstanding checks",
              })}
              {picker("Sort", "order", {
                newest: "Newest first",
                oldest: "Oldest first",
                elapsed: "Longest elapsed",
              })}
              <button className="link" onClick={() => go({})}>
                Reset
              </button>
            </div>
          )}
          {!job && (!data || key !== url)
            ? !error && <Loading title="Loading claims" />
            : data && (
                <Boundary title="Loading operations">
                  {queue ? (
                    <section className="panel queue-panel">
                      <header>
                        <b>{count} claims</b>
                        {!!data.counts[1] && (
                          <button
                            className="link"
                            disabled={opening}
                            onClick={oldest}
                          >
                            Open oldest awaiting review
                          </button>
                        )}
                      </header>
                      {!!data.senior && !!selected.length && (
                        <Refresh
                          api={api}
                          versions={Object.fromEntries(
                            selected.map((r) => [r.job, epochs[r.job]]),
                          )}
                          jobs={Object.fromEntries(
                            selected.map((r) => [r.job, selection[r.job]]),
                          )}
                          labels={selected.map((r) => r.claim_id)}
                          done={() => {
                            select({});
                            reload();
                          }}
                        />
                      )}
                      <QueueTable
                        hidden={hidden}
                        set={setHidden}
                        rows={rows}
                        viewer={demo}
                        operator={!!data.senior}
                        selection={selection}
                        toggle={(r, on) => {
                          const next = { ...selection };
                          if (on) {
                            remember((old) => ({
                              ...old,
                              [r.job]: r.ownership ?? 0,
                            }));
                            next[r.job] = r.revision ?? 0;
                          } else delete next[r.job];
                          select(next);
                        }}
                        open={open}
                        scrollRef={(el) => {
                          scroll.current = el;
                          if (el && position.current) {
                            el.scrollTop = position.current;
                            position.current = 0;
                          }
                        }}
                      />
                      {!rows.length && (
                        <p>
                          No matching claims.{" "}
                          <button className="link" onClick={() => go({})}>
                            View all claims
                          </button>
                        </p>
                      )}
                      <footer>
                        <button
                          className="ghost"
                          disabled={filters.page <= 1}
                          onClick={() => change({ page: filters.page - 1 })}
                        >
                          Previous
                        </button>
                        Page {filters.page} of {pages}
                        <button
                          className="ghost"
                          disabled={filters.page >= pages}
                          onClick={() => change({ page: filters.page + 1 })}
                        >
                          Next
                        </button>
                      </footer>
                    </section>
                  ) : (
                    !job && <Overview data={data} go={go} />
                  )}
                </Boundary>
              )}
        </div>
        {!demo && dialog && (
          <Boundary title="Preparing intake">
            {dialog === "new" ? (
              <Intake
                api={api}
                close={() => show("")}
                accepted={(id) => {
                  change({ ...defaults(false), source: "manual" });
                  show("");
                  open(id);
                }}
              />
            ) : (
              <Batch
                api={api}
                close={() => {
                  show("");
                  reload();
                }}
              />
            )}
          </Boundary>
        )}
      </main>
    </div>
  );
}
