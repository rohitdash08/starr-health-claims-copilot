import { ActivityTimeline } from "./ActivityTimeline";
import { MessageSquareText } from "lucide-react";
import { Original } from "../documents/Original";
import { Operations } from "./Operations";
import { ActionDialog } from "../../components/ActionDialog";
import { processingLabel } from "../claim-intake/submission";
import { ClaimSummary, Ledger } from "./Presentation";
import { Boundary, Loading } from "../../components/ui";
import {
  Refresh,
  type CorrectionForm,
  active as processing,
} from "../reassessment/Refresh";
import { NameCheck } from "../documents/NameCheck";
import { lazy } from "react";
import { useEffect, useState, useRef } from "react";
import { ArrowLeft, ScanLine } from "lucide-react";
import { type Api } from "../../services/api";
import {
  readable,
  mayReassess,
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
  rupees,
} from "../claims/domain";
const Evidence = lazy(() => import("../documents/Evidence"));
const stepLabels = new Map([
  ["evidence", "Evidence reviewed"],
  ["corroborated_name", "Name corroborated"],
  ["date_consistency", "Dates checked"],
  ["rules_and_fraud", "Policy rules and fraud checks"],
  ["policy_explanation", "Policy explanation"],
  ["verify_decision", "Recommendation validated"],
]);
const Assistant = lazy(() =>
  import("../assistant/Assistant").then((m) => ({ default: m.Assistant })),
);
export function Review({
  api,
  job,
  user,
  back,
  invalidate,
}: {
  api: Api;
  job: string;
  user: string;
  back: () => void;
  invalidate: () => void;
}) {
  const [settlement, track] = useState<Snapshot["state"]>();
  const [notice, notify] = useState("");
  useEffect(() => {
    if (notice) {
      const timer = setTimeout(() => notify(""), 6500);
      return () => clearTimeout(timer);
    }
  }, [notice]);
  const [d, set] = useState<Detail>(),
    [error, err] = useState(""),
    [draft, confirmReview] = useState<Action>(),
    [assistant, showAssistant] = useState(false),
    [expanded, expand] = useState(false),
    [tab, t] = useState("Checks"),
    [idx, i] = useState(0),
    [line, l] = useState(-1),
    [busy, wait] = useState(false),
    [revision, bump] = useState(0),
    [sent, lock] = useState(false);
  const corrections = useRef<CorrectionForm>(null);
  const path = "/" + job;
  const demo = user === "sample-viewer";
  const openTab = (tab: string, clause?: string) => {
    const column = document.querySelector(".review-column");
    if (column && column.getBoundingClientRect().top < 0)
      column.scrollIntoView({ block: "start" });
    if (tab === "Assistant") showAssistant(true);
    t(tab);
    requestAnimationFrame(() => {
      const el = clause ? document.getElementById("clause-" + clause) : null;
      if (el instanceof HTMLDetailsElement) el.open = true;
      (el || document.querySelector(".detail-tabs"))?.scrollIntoView({
        block: "nearest",
      });
    });
  };
  useEffect(() => {
    let active = true,
      timer: number;
    const controller = new AbortController();
    async function read() {
      try {
        const data = await api<Detail>(path, undefined, false, {
          signal: controller.signal,
        });
        if (!active) return;
        set(data);
        i((index) =>
          index < (data.assessment?.documents.pages.length ?? 0) ? index : 0,
        );
        if (
          !data.assessment?.reasons.length &&
          !data.assessment?.result.fraud_flags.length
        ) {
          t((current) => (current === "Checks" ? "Bill lines" : current));
        }
        err("");
        if (processing(data.status) || processing(data.history?.[0]?.state))
          timer = window.setTimeout(read, 3000);
      } catch (e) {
        if (active) {
          err((e as Error).message);
          if (!controller.signal.aborted)
            timer = window.setTimeout(read, 12000);
        }
      }
    }
    void read();
    return () => {
      active = false;
      controller.abort();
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
    total = r?.fields.total_billed as number | null;
  const tasks = reviewTasks(pages);
  const review = d?.audit.find((x) => x.event === "review"),
    after = review?.detail.after;
  const view = (page: Page, n: number) => {
    i(pages.indexOf(page));
    l(n);
    if (n >= 0)
      requestAnimationFrame(() =>
        document
          .querySelector(".evidence")
          ?.scrollIntoView({ block: "nearest" }),
      );
  };
  const mine =
    !!d && d.assigned_to === user && d.review_state !== "pending senior review";
  const canEdit =
    mine && !!d && mayReassess(d, demo) && !processing(d.history?.[0]?.state);
  const checks = a && r ? outstanding(r.fraud_flags, a.reasons) : [];
  if (!d && !error)
    return <Loading title="Loading recommendation and evidence…" />;

  return (
    <>
      <button className="link" disabled={busy} onClick={back}>
        <ArrowLeft />
        Back to queue
      </button>
      <header className="patient-header">
        <div>
          <h1>
            {r?.fields.patient_name || d?.claim_id || "Claim unavailable"}
          </h1>
          {d && (
            <small>
              {[
                d.claim_id,
                d.policy_number,
                a?.citations[0]?.plan,
                r?.fields.hospital_name ?? r?.fields.hospital,
                r?.fields.admission_date,
                r?.fields.discharge_date,
              ]
                .filter(Boolean)
                .join(" · ")}
            </small>
          )}
        </div>
        {d && (
          <span className="badge workflow-status">
            {stage(d)} · {demo ? "Read only" : readable(d.source)}
          </span>
        )}
        {a && (
          <button
            onClick={() => openTab("Assistant")}
            aria-pressed={tab === "Assistant"}
          >
            <MessageSquareText /> Ask ClaimIQ
          </button>
        )}
      </header>
      {notice && (
        <div className="saved-notice" role="status">
          {notice}
        </div>
      )}
      {d && (
        <Operations
          settlement={settlement}
          done={(message) => {
            notify(message);
            confirmReview(undefined);
            invalidate();
            bump((n) => n + 1);
            requestAnimationFrame(() =>
              document.querySelector<HTMLElement>(".operations")?.focus(),
            );
          }}
          key={[job, user, d.ownership, d.history?.[0]?.revision].join("-")}
          d={d}
          user={user}
          api={api}
          reload={() => {
            invalidate();
            confirmReview(undefined);
            bump((n) => n + 1);
          }}
          decision={() => openTab("Decision")}
        />
      )}
      {d && !a && (
        <section className="panel pad" role="status">
          <h2>{processingLabel(d.status, d.processing_stage)}</h2>
          {d.status === "failed" ? (
            <>
              <p>
                Check the documents and service availability before retrying.
              </p>
              {!demo && d.source === "manual" && (
                <button
                  disabled={busy}
                  onClick={async () => {
                    wait(true);
                    try {
                      await api(path + "/retry", {});
                      bump((n) => n + 1);
                    } catch (e) {
                      err((e as Error).message);
                    } finally {
                      wait(false);
                    }
                  }}
                >
                  Retry processing
                </button>
              )}
            </>
          ) : (
            <>
              <progress aria-label="Claim processing" />
              <p>
                You can return to this claim from the queue. This page updates
                automatically.
              </p>
            </>
          )}
        </section>
      )}
      {d && a && r && (
        <>
          <ClaimSummary a={a} open={openTab} />
          <div
            className={
              tab === "Assistant" && expanded ? "split chat-wide" : "split"
            }
          >
            <Boundary title="Loading source pages">
              <Evidence
                key={a.documents.revision}
                {...{ api, path, pages, idx, line, view }}
              />
            </Boundary>
            <section tabIndex={-1} className="panel pad extracted">
              <h2>Extracted information</h2>
              <small>OCR confidence supports manual review.</small>
              {Object.entries({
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
                const hits = sources(pages, k, v),
                  matches = hits.filter((x) => x.match);
                const renderHit = (
                  { p, f, match }: (typeof hits)[number],
                  n: number,
                ) => (
                  <div key={n} className="source-links">
                    <button
                      className="link"
                      key={n}
                      onClick={() => view(p, f.line)}
                    >
                      <ScanLine />
                      File {p.ordinal + 1} · {p.kind} p.{p.page} ·{" "}
                      {match ? "Match" : String(f.value)}{" "}
                      {p.lines[f.line] &&
                        Math.round(p.lines[f.line].confidence) + "% OCR"}
                    </button>
                    {canEdit &&
                      p.lines[f.line] &&
                      [
                        "patient_name",
                        "diagnosis",
                        "age",
                        "total_billed",
                        "admission_date",
                        "discharge_date",
                      ].includes(k) && (
                        <button
                          className="link"
                          aria-label={
                            "Correct " +
                            readable(k) +
                            " from file " +
                            (p.ordinal + 1) +
                            ", page " +
                            p.page
                          }
                          onClick={() => {
                            view(p, f.line);
                            corrections.current?.open(p, k, f.line);
                          }}
                        >
                          Correct
                        </button>
                      )}
                  </div>
                );
                return (
                  <article key={k}>
                    <p>{readable(k)}</p>
                    <strong>
                      {k === "total_billed" ? rupees(v) : (v ?? "Unavailable")}
                    </strong>
                    {a.confirmed?.some((c) => c.field === k) && (
                      <p>
                        Officer-confirmed evidence · Original readings below
                      </p>
                    )}
                    {!hits.length && <p>No linked evidence</p>}
                    {hits.filter((x) => !x.match).map(renderHit)}
                    {matches.length > 1 ? (
                      <details>
                        <summary>{matches.length} matching sources</summary>
                        {matches.map(renderHit)}
                      </details>
                    ) : (
                      matches.map(renderHit)
                    )}
                  </article>
                );
              })}
              {pages.some((page) =>
                page.fields.some((f) => f.field === "patient_name"),
              ) && (
                <details className="identity-compare">
                  <summary>Compare names and OCR confidence</summary>
                  <NameCheck
                    revision={a.documents.revision}
                    api={api}
                    pages={pages}
                    job={job}
                    view={view}
                    officer={!demo}
                  />
                </details>
              )}
            </section>
            <section className="panel pad review-column">
              {a.lookup_issue && (
                <p role="alert">
                  {a.lookup_issue === "not_found"
                    ? "Policy not found. Verify the policy number."
                    : "Policy unavailable. Reassess once lookup is restored."}{" "}
                  Eligibility and payment remain unverified.
                </p>
              )}

              {!demo && d.source !== "eval" && (
                <Refresh
                  ref={corrections}
                  api={api}
                  jobs={{ [job]: d.history?.[0]?.revision ?? 0 }}
                  detail={d}
                  readOnly={!mine && !d.reviewed_at}
                  done={() => bump((n) => n + 1)}
                  view={view}
                />
              )}
              {a.evidence_notes?.includes(
                "identical_bill_copies_counted_once",
              ) && (
                <p role="status">
                  Identical bill copies counted once. All source pages are
                  available for review.
                </p>
              )}
              <div
                className="tabs detail-tabs"
                role="group"
                aria-label="Review sections"
              >
                {[
                  ...(checks.length ? ["Checks"] : []),
                  "Bill lines",
                  "Policy",
                  "History",
                  "Assistant",
                  ...(user === "sample-viewer" ? [] : ["Decision"]),
                ].map((s) => (
                  <button
                    key={s}
                    aria-pressed={tab === s}
                    className={tab === s ? "on" : ""}
                    onClick={() => openTab(s)}
                  >
                    {s === "Checks"
                      ? s + " (" + checks.length + ")"
                      : s === "Decision" && mine && !d.reviewed_at
                        ? "Record decision"
                        : s}
                  </button>
                ))}
              </div>
              {assistant && (
                <div hidden={tab !== "Assistant"}>
                  <Boundary title="Opening assistant">
                    <Assistant
                      open={tab === "Assistant"}
                      expanded={expanded}
                      toggle={() => expand((v) => !v)}
                      claim={d.claim_id}
                      key={[
                        user,
                        job,
                        d.successful_revision,
                        a.documents.revision,
                        d.history?.[0]?.revision,
                        d.history?.[0]?.state,
                      ].join("-")}
                      suggestions={checks.map((x) => readable(x.code))}
                      officer={user}
                      revision={
                        d.successful_revision ??
                        d.history?.find((h) => h.state === "ready")?.revision ??
                        0
                      }
                      policy={(clause) => openTab("Policy", clause)}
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
                  </Boundary>
                </div>
              )}
              {tab === "Checks" && checks.length > 0 && (
                <div className="tasks">
                  <div className="review-head">
                    <ScanLine />
                    <b>
                      {d.reviewed_at
                        ? "Checks at assessment"
                        : "Verify evidence before deciding"}
                    </b>
                  </div>
                  <div className="signals">
                    {checks.map(({ code, action, fields }) => (
                      <details
                        key={code}
                        className="issue"
                        open={checks.length === 1}
                      >
                        <summary>
                          {readable(code)} ·{" "}
                          {d.reviewed_at ? "At review" : "Open"}
                        </summary>
                        <p>{action}</p>
                        <small>
                          {r.decision === "query"
                            ? "Blocks automatic clearance · officer verification required"
                            : "Check before recording a decision"}{" "}
                          {fields.length > 0 &&
                            " · " + fields.map(readable).join(", ")}
                        </small>
                        {canEdit && fields.length > 0 && (
                          <button
                            className="link"
                            onClick={() =>
                              document
                                .querySelector<HTMLElement>(".extracted")
                                ?.focus()
                            }
                          >
                            Check or correct extracted fields
                          </button>
                        )}
                        {d.name_check && !demo && !d.reviewed_at && (
                          <button
                            className="link"
                            onClick={() => t("Decision")}
                          >
                            Confirm spelling in decision
                          </button>
                        )}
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
                    ))}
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
                      Check prior submissions and repeated pages before drawing
                      a conclusion.
                    </p>
                  )}
                  {a.reasons.includes("verify_invoice_collision") && (
                    <p>
                      An invoice number also appears on another claim. Confirm
                      the hospital, patient and dates before treating it as a
                      duplicate.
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
              {tab === "Bill lines" && (
                <Ledger
                  a={a}
                  view={view}
                  policy={(c) => openTab("Policy", c)}
                />
              )}
              {tab === "Policy" &&
                (a.citations.length ? (
                  a.citations.map((x, n) => (
                    <details
                      key={n}
                      id={"clause-" + x.clause}
                      className="policy-quote"
                      open={n === 0}
                    >
                      <summary>
                        {x.plan} · {x.version || "Version unavailable"} §{" "}
                        {x.clause}
                      </summary>
                      <small>Assessment wording</small>
                      {!demo && x.version && (
                        <Original
                          key={[
                            job,
                            d.history?.[0]?.revision,
                            d.history?.[0]?.state,
                            n,
                          ].join("-")}
                          api={api}
                          path={path}
                          index={n}
                          revision={
                            d.history?.find((h) => h.state === "ready")
                              ?.revision ?? 0
                          }
                        />
                      )}
                      <blockquote>
                        {x.quote || "Quotation unavailable"}
                      </blockquote>
                      {x.explanation && (
                        <div className="interpretation">
                          <b>AI interpretation</b>
                          <p>{x.explanation}</p>
                          <p>Check against the original clause above.</p>
                        </div>
                      )}
                    </details>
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
                          {stepLabels.get(step.step) ?? "Processing step"} · +
                          {step.elapsed_ms} ms
                        </li>
                      ))}
                    </ol>
                  </details>
                </article>
              )}
              {!demo && tab === "History" && <ActivityTimeline d={d} />}
              {user !== "sample-viewer" &&
                tab === "Decision" &&
                processing(d.history?.[0]?.state) && (
                  <p role="status">
                    Reassessment in progress. Review the new recommendation
                    before deciding.
                  </p>
                )}
              {!demo &&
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
                      after.decision !== "query" && (
                        <>
                          <CoreStatus
                            track={track}
                            key={revision}
                            api={api}
                            path={path}
                            enabled={d.can_submit}
                            owner={review?.actor === user}
                            busy={busy}
                            send={() => save("submit", {})}
                          />
                          {!d.can_submit && (
                            <p>Core submission disabled for this deployment.</p>
                          )}
                        </>
                      )}
                  </article>
                ) : !mine ||
                  d.review_state === "awaiting evidence" ||
                  d.history?.[0]?.state === "failed" ? (
                  <p>
                    Start or accept review and resolve outstanding requests or
                    failed reassessments before deciding.
                  </p>
                ) : (
                  <form
                    key={d.history?.[0]?.revision ?? 0}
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
                          <option key={x} value={x}>
                            {readable(x)}
                          </option>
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
              {readable(r.decision)} · {rupees(r.payable_amount)}
            </strong>
          </article>
          <article>
            Your decision
            <strong>
              {readable(draft.decision)} · {rupees(draft.payable_amount)}
            </strong>
          </article>
          <p>Reason</p>
          <b>{draft.reason}</b>
          {r.fraud_flags.length > 0 && (
            <p className="notice">
              Check before saving · {r.fraud_flags.map(readable).join(", ")}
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
                  ownership: d.ownership,
                  revision: d?.history?.[0]?.revision ?? 0,
                });
              }}
            >
              Confirm review
            </button>
          </header>
        </dialog>
      )}
      {!a && error && (
        <div role="alert">
          {error}
          <button
            className="ghost"
            onClick={() => {
              err("");
              bump((n) => n + 1);
            }}
          >
            Retry
          </button>
        </div>
      )}
    </>
  );
}

const statuses = {
  not_sent: "Awaiting submission",
  unconfirmed: "No reference returned. Check the sandbox before recovery.",
  pending: "Submitted · reconciliation pending",
  attention:
    "Submitted · reconciliation needs attention. Review the reference.",
  matched: "Reconciled · reference and amount verified",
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
  track,
  enabled,
  api,
  path,
  owner,
  busy,
  send,
}: {
  api: Api;
  path: string;
  enabled: boolean;
  owner: boolean;
  busy: boolean;
  track: (state?: Snapshot["state"]) => void;
  send: () => Promise<void>;
}) {
  const [confirmSend, showSend] = useState(false);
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
        track(data.state);
        fail(false);
        if (data.state === "pending") timer = window.setTimeout(read, 15000);
      } catch {
        if (active) {
          set(undefined);
          track(undefined);
          fail(true);
        }
      }
    }
    void read();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [api, path, tick, track]);
  const action = enabled && coreAction(info?.state ?? "", owner);
  return (
    <div className="core-card" data-state={info?.state}>
      <small>CORE SYSTEM · SOAP</small>
      {action && confirmSend && (
        <ActionDialog
          title={action}
          action={action}
          close={() => showSend(false)}
          submit={send}
        >
          Send the recorded decision to the SOAP sandbox? Check the reference
          and amount before continuing.
        </ActionDialog>
      )}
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
        <button disabled={busy} onClick={() => showSend(true)}>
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
