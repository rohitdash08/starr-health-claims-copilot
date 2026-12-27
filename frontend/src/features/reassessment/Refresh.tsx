import { LineChanges } from "./LineChanges";
import { Original } from "../documents/Original";
import {
  useImperativeHandle,
  type Ref,
  useEffect,
  useRef,
  useState,
} from "react";
import type { Api } from "../../services/api";
import {
  readable,
  mayReassess,
  paise,
  rupees,
  type Detail,
  type Page,
} from "../claims/domain";

export type Correction = {
  ordinal: number;
  page: number;
  line: number;
  field: string;
  value: string;
  original?: unknown;
};
type Result = NonNullable<Detail["assessment"]>["result"];
export type Revision = {
  prior_policy_rules?: NonNullable<Detail["assessment"]>["policy_rules"] | null;
  prior_ledger?: NonNullable<Detail["assessment"]>["ledger"];
  retired_pages?: number[];
  attempts?: number;
  started?: string;
  finished?: string;
  receipt?: {
    replaces?: number;
    names: string[];
    ordinals: number[];
    category: string;
    notes: string;
  };
  revision: number;
  previous: number;
  reason: string;
  actor: string;
  requested: string;
  state: string;
  scope: string;
  trigger: string;
  before: Result;
  rules?: string;
  extraction?: string;
  network?: boolean | null;
  edit?: Correction;
  prior_value?: unknown;
  prior_reasons?: string[];
  citations?: {
    clause?: string;
    quote?: string;
    version?: string;
    model?: string;
  }[];
};
export const active = (state?: string) =>
  state === "queued" || state === "processing";

export type CorrectionForm = {
  open: (page: Page, field: string, line: number) => void;
};
export function Refresh({
  ref,
  api,
  readOnly,
  versions,
  labels,
  jobs,
  done,
  detail,
  view,
}: {
  ref?: Ref<CorrectionForm>;
  api: Api;
  jobs: Record<string, number>;
  done: () => void;
  detail?: Detail;
  view?: (page: Page, line: number) => void;
  readOnly?: boolean;
  versions?: Record<string, number>;
  labels?: string[];
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [busy, setBusy] = useState(false),
    [message, report] = useState(""),
    [token, setToken] = useState(""),
    [index, choose] = useState(-1);
  const history = detail?.history ?? [],
    latest = history[0],
    a = detail?.assessment;
  const count = Object.keys(jobs).length;
  const allowed = !readOnly && (!detail || mayReassess(detail, false));
  const entries = (a?.documents.pages ?? []).flatMap((p) =>
    p.fields
      .filter(
        (f) =>
          [
            "age",
            "patient_name",
            "admission_date",
            "discharge_date",
            "diagnosis",
            "total_billed",
          ].includes(f.field) && p.lines[f.line],
      )
      .map((f) => ({ p, f })),
  );
  const selected = entries[index];
  const finish = useRef(done);
  finish.current = done;
  useEffect(() => {
    if (!token) return;
    let live = true,
      timer: number;
    async function poll() {
      try {
        const rows = await api<{ state: string }[]>("/reassess/" + token);
        if (!live) return;
        const failed = rows.filter((x) => x.state === "failed").length,
          complete = rows.filter((x) => !active(x.state)).length;
        report(
          complete +
            " of " +
            rows.length +
            " processed · " +
            failed +
            " failed",
        );
        if (complete === rows.length) {
          setToken("");
          finish.current();
          return;
        }
      } catch {
        if (live) report("Progress unavailable. Retrying…");
      }
      if (live) timer = window.setTimeout(poll, 3000);
    }
    void poll();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [api, token]);
  function open(index = -1) {
    if (!allowed || !count || busy || token || active(latest?.state)) return;
    dialog.current?.querySelector("form")?.reset();
    report("");
    choose(index);
    dialog.current?.showModal();
  }
  useImperativeHandle(ref, () => ({
    open: (page, field, line) => {
      const index = entries.findIndex(
        ({ p, f }) => p === page && f.field === field && f.line === line,
      );
      if (index !== -1) open(index);
    },
  }));
  if (!detail && !count && !token && !message) return null;
  if (detail && !allowed && !history.length && !a?.confirmed?.length)
    return null;
  return (
    <section className="refresh-panel">
      {allowed && count > 0 && (
        <button
          disabled={busy || !!token || active(latest?.state)}
          onClick={() => open()}
        >
          {detail ? "Reassess or correct" : "Reassess selected (" + count + ")"}
        </button>
      )}
      <span role="status">{message}</span>
      {latest && (
        <p role="status">
          Revision {latest.revision} · {latest.state}{" "}
          {latest.state === "failed" &&
            "· Previous recommendation retained. Check evidence before retrying."}
        </p>
      )}
      {a?.confirmed?.map((c) => (
        <p key={JSON.stringify(c)}>
          Officer confirmed · File {c.ordinal + 1}, p. {c.page} ·{" "}
          {c.field.replaceAll("_", " ")} · {String(c.original)} →{" "}
          <strong>{c.value}</strong>
        </p>
      ))}
      {a && history.length > 0 && (
        <details>
          <summary>Recommendation history ({history.length})</summary>
          {history.map((h, i) => {
            const nextRules =
              i === 0 ? a.policy_rules : history[i - 1].prior_policy_rules;
            const next = i === 0 ? a.result : history[i - 1].before;
            const current =
              i === 0 ? a.reasons : (history[i - 1].prior_reasons ?? []);
            const prior = h.prior_reasons ?? [];
            const refs =
              (i === 0 ? a.citations : history[i - 1].citations) ?? [];
            const diff =
              paise(next.payable_amount) - paise(h.before.payable_amount);
            return (
              <article key={h.revision}>
                <strong>
                  v{h.previous} → v{h.revision} · {h.state}
                </strong>
                <p>
                  {h.trigger} · {h.scope} · {h.actor} ·{" "}
                  {new Date(h.requested).toLocaleString()}
                </p>
                <p>{h.reason}</p>
                {h.state === "ready" && nextRules && (
                  <p>
                    Financial rules{" "}
                    {h.prior_policy_rules?.version ?? "unrecorded"} →{" "}
                    {nextRules.version} · Co-payment{" "}
                    {h.prior_policy_rules
                      ? h.prior_policy_rules.applied_rate + "%"
                      : "unrecorded"}{" "}
                    → {nextRules.applied_rate}%
                  </p>
                )}
                {h.network != null && (
                  <p>
                    Hospital verified as {h.network ? "network" : "non-network"}
                  </p>
                )}
                {h.state === "ready" && (
                  <LineChanges
                    before={h.prior_ledger}
                    after={i === 0 ? a.ledger : history[i - 1].prior_ledger}
                  />
                )}
                {h.receipt?.replaces != null && (
                  <p>
                    File {h.receipt.replaces + 1}{" "}
                    {h.state === "ready"
                      ? "superseded by"
                      : "proposed for replacement by"}{" "}
                    file {h.receipt.ordinals[0] + 1}
                    {detail &&
                      h.retired_pages?.map((page) => (
                        <PriorImage
                          key={page}
                          page={page}
                          api={api}
                          path={
                            "/" +
                            detail.job +
                            "/" +
                            h.receipt!.replaces +
                            "/" +
                            page
                          }
                        />
                      ))}
                  </p>
                )}
                {!h.citations?.length && (
                  <p>Historical policy evidence unavailable.</p>
                )}
                {detail &&
                  h.citations?.map(
                    (ref, index) =>
                      ref.version && (
                        <details key={index}>
                          <summary>
                            Prior §{ref.clause} · {ref.version}
                          </summary>
                          <p>{ref.quote}</p>
                          <Original
                            api={api}
                            path={"/" + detail.job}
                            index={index}
                            revision={h.previous}
                          />
                        </details>
                      ),
                  )}
                {h.receipt && (
                  <p>
                    Received · {h.receipt.category} ·{" "}
                    {h.receipt.names
                      .map(
                        (name, j) =>
                          "#" + (h.receipt!.ordinals[j] + 1) + " " + name,
                      )
                      .join(", ")}{" "}
                    · {h.receipt.notes}
                  </p>
                )}
                {h.state === "ready" && (
                  <>
                    <p>
                      Resolved checks ·{" "}
                      {prior
                        .filter((x) => !current.includes(x))
                        .map(readable)
                        .join(", ") || "None"}
                    </p>
                    <p>
                      Outstanding ·{" "}
                      {current
                        .map(
                          (x) =>
                            (prior.includes(x) ? "" : "New · ") + readable(x),
                        )
                        .join(", ") || "None"}
                    </p>

                    {[h.citations ?? [], refs].map((list, j) => (
                      <p key={j}>
                        {j ? "Current" : "Previous"} clauses ·{" "}
                        {list
                          .map((x) => x.version + " §" + x.clause)
                          .join(", ") || "None"}
                      </p>
                    ))}
                  </>
                )}
                <p>
                  Prior checks ·{" "}
                  {h.prior_reasons?.map(readable).join(", ") || "None recorded"}
                </p>
                <p>
                  {[
                    ...new Set(
                      h.citations
                        ?.flatMap((c) => [c.version, c.model])
                        .filter(Boolean),
                    ),
                  ].join(" · ")}
                </p>
                {h.state === "ready" &&
                  Object.entries(h.before.fields)
                    .filter(([key, value]) => value !== next.fields[key])
                    .map(([key, value]) => (
                      <p key={key}>
                        {key.replaceAll("_", " ")} ·{" "}
                        {String(value ?? "Missing")} →{" "}
                        {String(next.fields[key] ?? "Missing")}
                      </p>
                    ))}
                {h.edit && (
                  <p>
                    {readable(h.edit.field)} · {String(h.prior_value)} →{" "}
                    {h.edit.value}
                  </p>
                )}
                <p>
                  {h.rules} · {h.extraction} · {h.before.decision}{" "}
                  {rupees(h.before.payable_amount)}
                  {h.state === "ready" && (
                    <>
                      {" "}
                      → {next.decision} {rupees(next.payable_amount)} (Δ{" "}
                      {rupees(diff / 100)})
                    </>
                  )}
                </p>
                {h.state === "ready" && (
                  <p>
                    Flags ·{" "}
                    {h.before.fraud_flags.map(readable).join(", ") || "None"} →{" "}
                    {next.fraud_flags.map(readable).join(", ") || "None"}
                  </p>
                )}
              </article>
            );
          })}
        </details>
      )}
      <dialog ref={dialog} aria-label="Reassess recommendations">
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            const data = new FormData(e.currentTarget);
            const reason = String(data.get("reason")).trim();
            if (!reason || busy) return;
            const id = crypto.randomUUID();
            const edit = selected
              ? {
                  field: selected.f.field,
                  line: selected.f.line,
                  page: selected.p.page,
                  ordinal: selected.p.ordinal,
                  value: data.get("value"),
                }
              : null;
            setBusy(true);
            report("");
            try {
              await api("/reassess", {
                token: id,
                jobs,
                team: !!versions,
                ownership:
                  versions ??
                  (detail ? { [detail.job]: detail.ownership } : {}),
                reason,
                network: data.get("network")
                  ? data.get("network") === "yes"
                  : undefined,
                edit,
                retain_original: data.has("retain_original"),
                scope: data.has("retain_original") ? "full" : data.get("scope"),
                finalized: data.has("finalized"),
              });
              dialog.current?.close();
              setToken(id);
              report("Queued");
              if (detail) finish.current();
            } catch (error) {
              report((error as Error).message);
            } finally {
              setBusy(false);
            }
          }}
        >
          {latest?.state === "failed" && latest.receipt?.replaces != null && (
            <label>
              <input type="checkbox" name="retain_original" />
              Withdraw failed replacement and re-extract both files for manual
              review. The original remains active.
            </label>
          )}
          {labels && <p>Selected claims · {labels.join(", ")}</p>}
          <h2>
            {selected
              ? "Correct " + readable(selected.f.field)
              : "Reassess " + (detail?.claim_id ?? count + " selected claims")}
          </h2>
          <p>
            Previous results and officer decisions remain available. No core
            submission will be sent.
          </p>
          {detail?.source === "manual" && !versions && (
            <label>
              Verified hospital status
              <select name="network" defaultValue="">
                <option value="">Keep current status</option>
                <option value="yes">Network</option>
                <option value="no">Non-network</option>
              </select>
            </label>
          )}
          <label>
            Scope
            <select name="scope">
              <option value="adjudication">Use existing evidence</option>
              <option value="full">Run fresh OCR and adjudicate</option>
            </select>
          </label>
          {detail && (
            <label>
              Evidence
              <select
                value={index}
                onChange={(e) => {
                  const next = Number(e.target.value);
                  choose(next);
                  const entry = entries[next];
                  if (entry) view?.(entry.p, entry.f.line);
                }}
              >
                <option value={-1}>No correction</option>
                {entries.map(({ p, f }, i) => (
                  <option key={i} value={i}>
                    {p.kind} · File {p.ordinal + 1}, p. {p.page} ·{" "}
                    {f.field.replaceAll("_", " ")} · {String(f.value)}
                  </option>
                ))}
              </select>
            </label>
          )}
          {selected && (
            <>
              <button
                className="link"
                type="button"
                onClick={() => {
                  view?.(selected.p, selected.f.line);
                  dialog.current?.close();
                }}
              >
                Inspect original line · {selected.p.lines[selected.f.line].text}
              </button>
              <label>
                Officer-confirmed value
                <input
                  key={JSON.stringify([index, selected.f.value])}
                  name="value"
                  required
                  maxLength={300}
                  defaultValue={String(selected.f.value ?? "")}
                  type={selected.f.field.endsWith("_date") ? "date" : "text"}
                />
              </label>
              {selected.f.field === "total_billed" && (
                <p>
                  Enter rupees with up to two decimal places. Bill verification
                  remains required.
                </p>
              )}
            </>
          )}
          <label>
            Reason
            <textarea
              required
              name="reason"
              maxLength={500}
              onChange={(e) =>
                e.target.setCustomValidity(
                  e.target.value.trim() ? "" : "Enter a reason",
                )
              }
            />
          </label>
          {detail?.reviewed_at && (
            <label>
              <input type="checkbox" required name="finalized" /> I authorize
              reassessment of this finalized claim.
            </label>
          )}
          {message && <p role="alert">{message}</p>}
          <button
            type="button"
            className="ghost"
            onClick={() => dialog.current?.close()}
          >
            Cancel
          </button>
          <button disabled={busy}>
            {busy ? "Queuing…" : "Confirm reassessment"}
          </button>
        </form>
      </dialog>
    </section>
  );
}

function PriorImage({
  page,
  api,
  path,
}: {
  page: number;
  api: Api;
  path: string;
}) {
  const [src, set] = useState(""),
    [busy, wait] = useState(false),
    [error, fail] = useState("");
  useEffect(() => {
    if (!busy) return;
    const ctrl = new AbortController();
    api<Blob>(path, undefined, true, { signal: ctrl.signal })
      .then((blob) => {
        if (!ctrl.signal.aborted) set(URL.createObjectURL(blob));
      })
      .catch(() => {
        if (!ctrl.signal.aborted) fail("Original page unavailable.");
      })
      .finally(() => {
        if (!ctrl.signal.aborted) wait(false);
      });
    return () => ctrl.abort();
  }, [busy, path, api]);
  useEffect(
    () => () => {
      if (src) URL.revokeObjectURL(src);
    },
    [src],
  );
  return src ? (
    <a target="_blank" rel="noopener noreferrer" href={src}>
      Open original page {page}
    </a>
  ) : (
    <button className="ghost" disabled={busy} onClick={() => wait(true)}>
      {error || "Load original page " + page}
    </button>
  );
}
