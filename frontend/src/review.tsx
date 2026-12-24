import { useEffect, useState, useRef } from "react";
import { ArrowLeft, ZoomIn, ZoomOut, ScanLine } from "lucide-react";
import { type Api } from "./api";
import {
  type Detail,
  type Page,
  valid,
  stage,
  sources,
  reviewTasks,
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
    [tab, t] = useState("Fields"),
    [idx, i] = useState(0),
    [line, l] = useState(-1),
    [busy, wait] = useState(false),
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
        if (["queued", "processing"].includes(data.status))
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
  }, [api, path]);
  async function save(endpoint: string, data: unknown) {
    wait(true);
    err("");
    try {
      await api(path + "/" + endpoint, data);
      lock(true);
      set(await api<Detail>(path));
      t("History");
    } catch (e) {
      lock(true);
      err((e as Error).message + " Reopen the claim to verify its status.");
    } finally {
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
                {[...new Set([...r.fraud_flags, ...a.reasons])].map((code) => (
                  <span key={code}>{code.replaceAll("_", " ")}</span>
                ))}
              </div>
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
          <div className="split">
            <section className="panel pad">
              <div className="tabs">
                {["Fields", "Bill lines", "Policy", "History", "Decision"].map(
                  (s) => (
                    <button
                      key={s}
                      className={tab === s ? "on" : ""}
                      onClick={() => t(s)}
                    >
                      {s}
                    </button>
                  ),
                )}
              </div>
              {tab === "Fields" &&
                Object.entries(r.fields).map(([k, v]) => {
                  const hits = sources(pages, k, v);
                  return (
                    <article key={k}>
                      <p>{k.replaceAll("_", " ")}</p>
                      <strong>
                        {k === "total_billed"
                          ? rupees(v)
                          : (v ?? "Unavailable")}
                      </strong>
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
                    <details>
                      <summary>Event details</summary>
                      <pre>{JSON.stringify(x.detail, null, 2)}</pre>
                    </details>
                  </article>
                ))}
              {tab === "Decision" &&
                (d.reviewed_at ? (
                  <article>
                    <h2>
                      {after?.decision} · {rupees(after?.payable_amount)}
                    </h2>
                    <p>{after?.reason}</p>
                    {d.can_submit &&
                      d.source === "manual" &&
                      review?.actor === user &&
                      after &&
                      after.decision !== "query" &&
                      !d.audit.some((x) => x.event === "core") && (
                        <button
                          disabled={busy}
                          onClick={() => {
                            if (
                              confirm(
                                "Send this reviewed decision to the SOAP sandbox?",
                              )
                            )
                              void save("submit", {});
                          }}
                        >
                          Send to core
                        </button>
                      )}
                  </article>
                ) : (
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      const f = new FormData(e.currentTarget),
                        action = {
                          decision: String(f.get("decision")),
                          payable_amount: Number(f.get("amount")),
                          reason: String(f.get("reason")).trim(),
                        };
                      if (!valid(action, total)) {
                        err(
                          "Check the amount against the bill and enter a reason.",
                        );
                        return;
                      }
                      if (
                        confirm(
                          "Record " +
                            action.decision +
                            " for " +
                            rupees(action.payable_amount) +
                            "? This review is final.",
                        )
                      )
                        void save("review", action);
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
                      Approve the full bill, enter a lower positive amount for
                      partial, or zero for reject. Query holds the claim for
                      clarification.
                    </p>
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
                    {p.lines.map((x, n) => (
                      <button className="link" key={n} onClick={() => l(n)}>
                        {x.text}
                      </button>
                    ))}
                  </details>
                </>
              ) : (
                <p>No preview available</p>
              )}
            </section>
          </div>
        </>
      )}
      {!a && error && <p role="alert">{error}</p>}
    </>
  );
}
