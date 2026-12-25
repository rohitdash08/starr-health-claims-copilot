import { Refresh,active as processing } from "./Refresh";
import { NameCheck } from "./NameCheck";
import { Assistant } from "./Assistant";
import { useEffect, useState, useRef } from "react";
import { ArrowLeft, ZoomIn, ZoomOut, ScanLine } from "lucide-react";
import { type Api } from "./api";
import {
  coreAction,
  type Detail,
  type Action,
  type Page,
  valid,
  stage,
  sources,
  reviewTasks,
  outstanding,
  invoiceChecks,
  reviewSummary,
  paise,
  rupees,
} from "./domain";
function Preview({
  api,
  path,
  p,
  line,
}: {
  api: Api;
  path: string;
  p: Page;
  line: number;
}) {
  const [src, set] = useState(""),
    [zoom, z] = useState(100);
  const mark = useRef<HTMLDivElement>(null);
  useEffect(() => {
    let active = true,
      url = "";
    api<Blob>(path, undefined, true)
      .then((blob) => {
        if (active) {
          url = URL.createObjectURL(blob);
          set(url);
        }
      })
      .catch(() => set("error"));
    return () => {
      active = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [path, api]);
  const row = p.lines[line];
  const focus = () =>
    mark.current?.scrollIntoView({ block: "nearest", inline: "nearest" });
  useEffect(() => {
    focus();
  }, [line, zoom]);
  return (
    <>
      <aside>
        <button
          className="ghost"
          aria-label="Zoom out"
          onClick={() => z(Math.max(75, zoom - 25))}
        >
          <ZoomOut />
        </button>
        {zoom}%
        <button
          className="ghost"
          aria-label="Zoom in"
          onClick={() => z(Math.min(300, zoom + 25))}
        >
          <ZoomIn />
        </button>
      </aside>
      <p>
        {row
          ? row.text + " · OCR confidence " + Math.round(row.confidence) + "%"
          : "Choose a field or charge to locate its source."}
      </p>
      <div className="paper">
        {src && src !== "error" ? (
          <div style={{ width: zoom + "%", position: "relative" }}>
            <img
              onLoad={focus}
              alt={"Document " + (p.ordinal + 1) + " page " + p.page}
              src={src}
            />
            {row && (
              <div
                className="mark"
                ref={mark}
                style={{
                  left: row.box[0] * 100 + "%",
                  top: row.box[1] * 100 + "%",
                  width: (row.box[2] - row.box[0]) * 100 + "%",
                  height: (row.box[3] - row.box[1]) * 100 + "%",
                }}
              />
            )}
          </div>
        ) : src ? (
          "Preview unavailable"
        ) : (
          "Loading page…"
        )}
      </div>
    </>
  );
}
export function Review({
  api,
  job,
  user,
  back,
}: {
  api: Api;
  job: string;
  user: string;
  back: () => void;
}) {
  const [d, set] = useState<Detail>(),
    [error, err] = useState(""),
    [draft, confirmReview] = useState<Action>(),
    [needle, find] = useState(""),
    [tab, t] = useState("Fields"),
    [idx, i] = useState(0),
    [line, l] = useState(-1),
    [busy, wait] = useState(false),
    [revision, bump] = useState(0),
    [sent, lock] = useState(false);
  const path = "/" + job;
  useEffect(() => {
    let active = true,
      timer: number;
    async function read() {
      try {
        const data = await api<Detail>(path);
        if (!active) return;
        set(data);
        if (processing(data.status)||processing(data.history?.[0]?.state))
          timer = window.setTimeout(read, 3000);
      } catch (e) {
        if (active) err((e as Error).message);
      }
    }
    void read();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [api, path, revision]);
  async function save(endpoint: string, data: unknown) {
    wait(true);
    err("");
    try {
      await api(path + "/" + endpoint, data);
      lock(true);
      set(await api<Detail>(path));
      t("Decision");
    } catch (e) {
      lock(true);
      err(
        endpoint === "submit"
          ? "Submission unresolved. Verify the core status below before taking action."
          : (e as Error).message + " Reopen the claim to verify its status.",
      );
    } finally {
      if (endpoint === "submit") bump((n) => n + 1);
      wait(false);
    }
  }
  const a = d?.assessment,
    r = a?.result,
    pages = a?.documents.pages ?? [],
    p = pages[idx],
    total = r?.fields.total_billed as number | null,
    sum = a?.ledger.reduce((n, x) => n + paise(x.billed), 0) ?? 0;
  const tasks = reviewTasks(pages);
  const review = d?.audit.find((x) => x.event === "review"),
    after = review?.detail.after;
  const view = (page: Page, n: number) => {
    i(pages.indexOf(page));
    l(n);
  };
  return (
    <>
      <button className="link" disabled={busy} onClick={back}>
        <ArrowLeft />
        Back to queue
      </button>
      <header>
        <h1>{d?.claim_id ?? "Opening claim…"}</h1>
        {d && <b>{stage(d)}</b>}
      </header>
      {d && !a && (
        <p>
          {d.status === "failed"
            ? "Processing failed. Check the source files."
            : "Waiting for analysis. This page refreshes automatically."}
        </p>
      )}
      {d && a && r && (
        <>
          <ol className="journey" aria-label="Claim progress">
            {[
              "Received",
              "Evidence available",
              "Assessed",
              "Officer review",
            ].map((title, n) => (
              <li
                key={title}
                data-done={
                  n === 1 ? pages.length > 0 : n !== 3 || !!d.reviewed_at
                }
              >
                {n + 1} · {title}
                {n === 1
                  ? " (" + pages.length + " pages)"
                  : n === 3 && d.reviewed_at
                    ? " complete"
                    : ""}
              </li>
            ))}
          </ol>
          <section className="panel summary">
            {[
              ["Billed", rupees(total)],
              ["Ledger sum", a.ledger.length ? rupees(sum / 100) : "—"],
              [
                "Lines minus billed",
                total != null && a.ledger.length
                  ? rupees((sum - paise(total)) / 100)
                  : "—",
              ],
              ["Suggested payable", rupees(r.payable_amount)],
              ["Recommendation", r.decision],
            ].map(([k, v]) => (
              <div key={k}>
                {k}
                <strong>{v}</strong>
              </div>
            ))}
          </section>
          {user !== "sample-viewer" && d.source !== "eval" && (
            <Refresh
              api={api}
              jobs={{ [job]: d.history?.[0]?.revision ?? 0 }}
              detail={d}
              done={() => bump((n) => n + 1)}
              view={view}
            />
          )}
          {d?.eligible_in_full && total != null && (
            <p className="notice">
              Approved recommendation for all eligible charges. Clause 5.1
              excludes {rupees((paise(total) - paise(r.payable_amount)) / 100)}.
              Payable: {rupees(r.payable_amount)}. Officer confirmation is
              required.
            </p>
          )}
          {a.evidence_notes?.includes("identical_bill_copies_counted_once") && (
            <p role="status">
              Identical bill copies counted once. All source pages are available
              for review.
            </p>
          )}
          {!!(r.fraud_flags.length || a.reasons.length) && (
            <div className="notice">
              <div className="review-head">
                <ScanLine />
                <b>Verify evidence before deciding</b>
              </div>
              <div className="signals">
                {outstanding(r.fraud_flags, a.reasons).map(
                  ({ code, action, fields }) => (
                    <details key={code} className="issue">
                      <summary>{code.replaceAll("_", " ")}</summary>
                      <p>{action}</p>
                      {fields.flatMap((field) =>
                        sources(pages, field, r.fields[field]).map(
                          ({ p, f }, n) => (
                            <button
                              className="ghost"
                              key={field + n}
                              onClick={() => view(p, f.line)}
                            >
                              {p.kind} · File {p.ordinal + 1}, p. {p.page} ·{" "}
                              {field.replaceAll("_", " ")} · {String(f.value)}
                            </button>
                          ),
                        ),
                      )}
                      {/bill|amount|item|total|room/.test(code) && (
                        <button
                          className="link"
                          onClick={() => t("Bill lines")}
                        >
                          Inspect bill lines
                        </button>
                      )}
                    </details>
                  ),
                )}
              </div>
              {(a.reasons.includes("verify_spelling") ||
                r.fraud_flags.includes("name_age_mismatch")) && (
                <NameCheck
                  key={job + a.documents.revision}
                  revision={a.documents.revision}
                  api={api}
                  pages={pages}
                  job={job}
                  view={view}
                  officer={user !== "sample-viewer"}
                />
              )}
              {r.fraud_flags.includes("duplicate_bill") && (
                <p>
                  Check prior submissions and repeated pages before drawing a
                  conclusion.
                </p>
              )}
              {a.reasons.includes("verify_invoice_collision") && (
                <p>
                  An invoice number also appears on another claim. Confirm the
                  hospital, patient and dates before treating it as a duplicate.
                </p>
              )}
              {a.reasons.includes("verify_bill_similarity") && (
                <p>
                  Compare the itemised charges and issuer. The match needs
                  verification.
                </p>
              )}
              {invoiceChecks(pages, a.reasons).map((check) => (
                <button
                  key={check.label}
                  className="inspect"
                  onClick={() => {
                    view(check.page, check.line);
                    t("Bill lines");
                  }}
                >
                  {check.label}
                </button>
              ))}
              {tasks.map((task) => (
                <button
                  key={task.label}
                  className="inspect"
                  onClick={() => {
                    view(task.page, task.line);
                    t("Bill lines");
                    requestAnimationFrame(() =>
                      document
                        .querySelector(".evidence")
                        ?.scrollIntoView({ block: "nearest" }),
                    );
                  }}
                >
                  <span>{task.label}</span>
                  <span>
                    Original <b>{task.original}</b>
                  </span>
                  <span>
                    Provisional <b>{task.candidate}</b>
                  </span>
                  <span>Inspect source →</span>
                </button>
              ))}
            </div>
          )}
          <Assistant
            api={api}
            job={job}
            pages={pages}
            view={(page, line) => {
              view(page, line);
              requestAnimationFrame(() =>
                document
                  .querySelector(".evidence")
                  ?.scrollIntoView({ block: "nearest" }),
              );
            }}
          />
          <div className="split">
            <section className="panel pad">
              <div className="tabs">
                {[
                  "Fields",
                  "Bill lines",
                  "Policy",
                  "History",
                  ...(user === "sample-viewer" ? [] : ["Decision"]),
                ].map((s) => (
                  <button
                    key={s}
                    className={tab === s ? "on" : ""}
                    onClick={() => t(s)}
                  >
                    {s}
                  </button>
                ))}
              </div>
              {tab === "Fields" &&
                Object.entries({
                  ...r.fields,
                  ...(pages.some((page) =>
                    page.fields.some((f) => f.field === "age"),
                  )
                    ? {
                        age:
                          a.confirmed?.find((c) => c.field === "age")?.value ??
                          "See document values",
                      }
                    : {}),
                }).map(([k, v]) => {
                  const hits = sources(pages, k, v);
                  return (
                    <article key={k}>
                      <p>{k.replaceAll("_", " ")}</p>
                      <strong>
                        {k === "total_billed"
                          ? rupees(v)
                          : (v ?? "Unavailable")}
                      </strong>
                      {a.confirmed?.some((c) => c.field === k) && (
                        <p>
                          Officer-confirmed evidence · Original readings below
                        </p>
                      )}
                      {!hits.length && <p>No linked evidence</p>}
                      {hits.map(({ p, f, match }, n) => (
                        <button
                          className="link"
                          key={n}
                          onClick={() => view(p, f.line)}
                        >
                          <ScanLine />
                          File {p.ordinal + 1} · {p.kind} p.{p.page} ·{" "}
                          {match ? "Match" : String(f.value)}
                        </button>
                      ))}
                    </article>
                  );
                })}
              {tab === "Bill lines" &&
                (a.ledger.length ? (
                  a.ledger.map((x, n) => {
                    const page = pages.find(
                      (p) => p.ordinal === x.ordinal && p.page === x.page,
                    );
                    return (
                      <article key={n}>
                        <button
                          className="link"
                          disabled={!page}
                          onClick={() => page && view(page, x.line)}
                        >
                          {x.label}
                          <ScanLine />
                        </button>
                        <strong>
                          {rupees(x.billed)} → {rupees(x.payable)}
                        </strong>
                        <p>{x.reason}</p>
                      </article>
                    );
                  })
                ) : (
                  <p>No itemised bill available.</p>
                ))}
              {tab === "Policy" &&
                (a.citations.length ? (
                  a.citations.map((x, n) => (
                    <article key={n}>
                      <b>
                        {x.plan} § {x.clause} · p. {x.page}
                      </b>
                      <p>{x.quote}</p>
                      {x.explanation && (
                        <div className="notice">
                          <b>
                            AI explanation · verify against the clause above
                          </b>
                          <p>{x.explanation}</p>
                        </div>
                      )}
                    </article>
                  ))
                ) : (
                  <p>No citations returned.</p>
                ))}
              {tab === "History" && user === "sample-viewer" && (
                <p>
                  Officer notes are private. This view shows automated analysis
                  only.
                </p>
              )}
              {tab === "History" && a.workflow && (
                <article>
                  <b>Automated review · {a.workflow.version}</b>
                  {reviewSummary(a).map((message) => (
                    <p key={message}>{message}</p>
                  ))}
                  <details>
                    <summary>Processing steps</summary>
                    <ol>
                      {a.workflow.steps.map((step) => (
                        <li key={step.step}>
                          {step.step.replaceAll("_", " ")} · +{step.elapsed_ms}{" "}
                          ms
                        </li>
                      ))}
                    </ol>
                  </details>
                </article>
              )}
              {tab === "History" &&
                d.audit.map((x, n) => (
                  <article key={n}>
                    <b>
                      {x.actor} · {x.event}
                    </b>
                    <p>
                      {new Date(x.at).toLocaleString("en-IN", {
                        timeZone: "Asia/Kolkata",
                      })}{" "}
                      IST
                    </p>
                    {x.detail.before && x.detail.after && (
                      <p>
                        {x.detail.before.decision} ·{" "}
                        {rupees(x.detail.before.payable_amount)} →{" "}
                        <strong>
                          {x.detail.after.decision} ·{" "}
                          {rupees(x.detail.after.payable_amount)}
                        </strong>
                        <br />
                        {x.detail.after.reason}
                      </p>
                    )}
                    <details>
                      <summary>Event details</summary>
                      <pre>{JSON.stringify(x.detail, null, 2)}</pre>
                    </details>
                  </article>
                ))}
              {user !== "sample-viewer" &&
                tab === "Decision" &&
                !processing(d.history?.[0]?.state) &&
                (d.reviewed_at ? (
                  <article>
                    <h2>
                      {after?.decision} · {rupees(after?.payable_amount)}
                    </h2>
                    <p>{after?.reason}</p>
                    {d.source === "manual" &&
                      after &&
                      after.decision !== "query" &&
                      (d.can_submit ? (
                        <CoreStatus
                          key={revision}
                          api={api}
                          path={path}
                          owner={review?.actor === user}
                          busy={busy}
                          send={() => void save("submit", {})}
                        />
                      ) : (
                        <p>Core submission disabled for this deployment.</p>
                      ))}
                  </article>
                ) : (
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      const f = new FormData(e.currentTarget),
                        action = {
                          decision: String(f.get("decision")),
                          payable_amount: Number(f.get("amount")),
                          name_verified: f.has("name_verified"),
                          reason: String(f.get("reason")).trim(),
                        };
                      if (
                        d?.name_check &&
                        ["approve", "partial"].includes(action.decision) &&
                        !action.name_verified
                      ) {
                        err(
                          "Confirm the member identity before approving payment.",
                        );
                        return;
                      }
                      if (
                        !valid(
                          action,
                          total,
                          d?.eligible_in_full || d?.name_check
                            ? r.payable_amount
                            : total,
                        )
                      ) {
                        err(
                          "Check the amount against the bill and enter a reason.",
                        );
                        return;
                      }
                      confirmReview(action);
                    }}
                  >
                    <label>
                      Officer decision
                      <select name="decision" defaultValue={r.decision}>
                        {["approve", "partial", "reject", "query"].map((x) => (
                          <option key={x}>{x}</option>
                        ))}
                      </select>
                    </label>
                    <label>
                      Payable amount (₹)
                      <input
                        required
                        type="number"
                        name="amount"
                        min="0"
                        step="0.01"
                        max={total ?? 0}
                        defaultValue={r.payable_amount}
                      />
                    </label>
                    <p>
                      For verified §5.1-only deductions approve the suggested
                      payable amount, otherwise the full bill. Enter a lower
                      positive amount for partial, or zero for reject. Query
                      holds the claim for clarification.
                    </p>
                    {d?.name_check && (
                      <label>
                        <input type="checkbox" name="name_verified" /> I checked
                        the original name evidence and confirmed the same
                        member. Approval is limited to{" "}
                        {rupees(r.payable_amount)}.
                      </label>
                    )}
                    <label>
                      Reason for decision
                      <textarea name="reason" required maxLength={500} />
                    </label>
                    <button disabled={busy || sent || d.status !== "ready"}>
                      Record decision
                    </button>
                  </form>
                ))}
              {error && <p role="alert">{error}</p>}
            </section>
            <section className="panel pad evidence">
              {p ? (
                <>
                  <header className="sourcebar">
                    <h2>Source evidence</h2>
                    <aside>
                      <button
                        className="ghost"
                        aria-label="Previous page"
                        disabled={!idx}
                        onClick={() => view(pages[idx - 1], -1)}
                      >
                        ‹
                      </button>
                      <span>
                        {idx + 1} / {pages.length}
                      </span>
                      <button
                        className="ghost"
                        aria-label="Next page"
                        disabled={idx >= pages.length - 1}
                        onClick={() => view(pages[idx + 1], -1)}
                      >
                        ›
                      </button>
                    </aside>
                  </header>
                  <select
                    aria-label="Source page"
                    value={idx}
                    onChange={(e) => {
                      i(Number(e.target.value));
                      l(-1);
                    }}
                  >
                    {pages.map((x, n) => (
                      <option key={n} value={n}>
                        File {x.ordinal + 1} · {x.kind} · page {x.page}
                      </option>
                    ))}
                  </select>
                  {p.amount_review && (
                    <div className="notice">
                      <b>Conflicting OCR amounts</b>
                      <p>
                        Original {rupees(p.amount_review.original)} ·
                        Provisional {rupees(p.amount_review.candidate)}. Check
                        the printed amount before recording a decision.
                      </p>
                      {p.amount_review.reads.map((read, n) => (
                        <p key={n}>
                          {read.text} · {Math.round(read.confidence)}% OCR
                          confidence
                        </p>
                      ))}
                      <button onClick={() => l(p.amount_review!.line)}>
                        Show original line
                      </button>
                    </div>
                  )}
                  <Preview
                    key={idx}
                    api={api}
                    path={path + "/" + p.ordinal + "/" + p.page}
                    p={p}
                    line={line}
                  />
                  <details>
                    <summary>OCR transcript</summary>
                    <input
                      type="search"
                      aria-label="Search transcript"
                      placeholder="Find text on this page"
                      value={needle}
                      onChange={(e) => find(e.target.value)}
                    />
                    {!p.lines.some((x) =>
                      x.text
                        .toLowerCase()
                        .includes(needle.trim().toLowerCase()),
                    ) && <p>No matching text on this page.</p>}
                    {p.lines.map(
                      (x, n) =>
                        x.text
                          .toLowerCase()
                          .includes(needle.trim().toLowerCase()) && (
                          <button className="link" key={n} onClick={() => l(n)}>
                            {x.text}
                          </button>
                        ),
                    )}
                  </details>
                </>
              ) : (
                <p>No preview available</p>
              )}
            </section>
          </div>
        </>
      )}
      {draft && r && d && (
        <dialog
          aria-labelledby="review-title"
          className="verify"
          ref={(node) => {
            if (node && !node.open) node.showModal();
          }}
          onCancel={() => confirmReview(undefined)}
        >
          <small>FINAL REVIEW</small>
          <h2 id="review-title">Confirm {d.claim_id}</h2>
          <p>
            This saves the review permanently. Sending to the core is a separate
            step.
          </p>
          <article>
            Recommendation
            <strong>
              {r.decision} · {rupees(r.payable_amount)}
            </strong>
          </article>
          <article>
            Your decision
            <strong>
              {draft.decision} · {rupees(draft.payable_amount)}
            </strong>
          </article>
          <p>Reason</p>
          <b>{draft.reason}</b>
          {r.fraud_flags.length > 0 && (
            <p className="notice">
              Check before saving ·{" "}
              {r.fraud_flags.map((x) => x.replaceAll("_", " ")).join(", ")}
            </p>
          )}
          <header>
            <button className="ghost" onClick={() => confirmReview(undefined)}>
              Edit
            </button>
            <button
              disabled={busy}
              onClick={() => {
                confirmReview(undefined);
                void save("review", {
                  ...draft,
                  revision: d?.history?.[0]?.revision ?? 0,
                });
              }}
            >
              Confirm review
            </button>
          </header>
        </dialog>
      )}
      {!a && error && <p role="alert">{error}</p>}
    </>
  );
}

const statuses = {
  not_sent: "Awaiting submission",
  unconfirmed: "No reference returned. Check the sandbox before recovery.",
  pending: "Awaiting verification",
  attention: "Automatic checks stopped. Review the reference.",
  matched: "Reference and amount verified",
};
type Snapshot = {
  state: keyof typeof statuses;
  reference?: string;
  remote_status?: string;
  attempts?: number;
  checks?: number;
  due_at?: string;
  history?: { actor: string; checked_at: string; outcome: string }[];
};
function ist(value: string) {
  return (
    new Date(value).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" }) +
    " IST"
  );
}
function CoreStatus({
  api,
  path,
  owner,
  busy,
  send,
}: {
  api: Api;
  path: string;
  owner: boolean;
  busy: boolean;
  send: () => void;
}) {
  const [info, set] = useState<Snapshot>(),
    [failed, fail] = useState(false),
    [tick, reload] = useState(0);
  useEffect(() => {
    let active = true,
      timer: number;
    async function read() {
      try {
        const data = await api<Snapshot>(path + "/core");
        if (!active) return;
        set(data);
        fail(false);
        if (data.state === "pending") timer = window.setTimeout(read, 15000);
      } catch {
        if (active) {
          set(undefined);
          fail(true);
        }
      }
    }
    void read();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [api, path, tick]);
  const action = coreAction(info?.state ?? "", owner);
  return (
    <div className="core-card" data-state={info?.state}>
      <small>CORE SYSTEM · SOAP</small>
      <h3 role="status">
        {failed
          ? "Status unavailable"
          : info
            ? statuses[info.state]
            : "Checking status…"}
      </h3>
      {info?.reference && (
        <p>
          Reference <strong>{info.reference}</strong> ·{" "}
          {info.remote_status || "Unverified"}
        </p>
      )}
      {info?.attempts !== undefined && (
        <p>
          {info.attempts} send attempts · {info.checks} checks
        </p>
      )}
      {info?.due_at && <p>Eligible for next check from {ist(info.due_at)}</p>}
      {info?.history?.map((h, i) => (
        <p key={i}>
          {ist(h.checked_at)} · {h.actor} · {h.outcome}
        </p>
      ))}
      {!owner && <p>Only the reviewing officer can take action.</p>}
      {action && (
        <button
          disabled={busy}
          onClick={() => {
            if (confirm(action + " in the SOAP sandbox?")) send();
          }}
        >
          {action}
        </button>
      )}
      <button
        className="ghost"
        disabled={busy}
        onClick={() => {
          set(undefined);
          fail(false);
          reload(tick + 1);
        }}
      >
        Refresh status
      </button>
    </div>
  );
}
