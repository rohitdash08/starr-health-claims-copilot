import { useState, useEffect } from "react";
import type { Api } from "../../services/api";
import { encode } from "../../services/api";
import { addFiles, type DocumentFile } from "../claim-intake/submission";
import type { Detail } from "../claims/domain";
import { active } from "../reassessment/Refresh";
import "./operations.css";

function Preview({ file }: { file: File }) {
  const [url, set] = useState("");
  useEffect(() => {
    const src = URL.createObjectURL(file);
    set(src);
    return () => URL.revokeObjectURL(src);
  }, [file]);
  return (
    <a href={url} target="_blank" rel="noopener noreferrer">
      {file.type.startsWith("image") && <img width="64" src={url} alt="" />}{" "}
      Preview {file.name}
    </a>
  );
}
export function Operations({
  d,
  user,
  api,
  reload,
  decision,
}: {
  d: Detail;
  user: string;
  api: Api;
  reload: () => void;
  decision: () => void;
}) {
  const [busy, wait] = useState(false),
    [message, report] = useState(""),
    [files, set] = useState<DocumentFile[]>([]),
    [token, reset] = useState(() => crypto.randomUUID?.() ?? "");
  const [category, choose] = useState("supporting");
  const replacement = category === "replacement invoice";
  const pages = d.assessment?.documents.pages ?? [];
  const invoices = [
    ...new Set(pages.filter((p) => p.kind === "bill").map((p) => p.ordinal)),
  ].filter((id) => pages.every((p) => p.ordinal !== id || p.kind === "bill"));
  const last = d.history?.[0],
    revision = last?.revision ?? 0,
    running = active(last?.state),
    mine = user === d.assigned_to,
    pending = d.review_state === "pending senior review",
    owner = d.assigned_to;
  const stages = (d.events ?? []).filter(
    (event) =>
      event.revision === revision &&
      event.attempt === (last?.attempts ?? d.attempts),
  );
  const latest = stages.at(-1);
  const requests = d.audit.filter(
    (a) =>
      a.event === "request" &&
      !d.audit.some(
        (b) => b.event === "resolve" && b.detail.request_id === a.id,
      ),
  );
  const can =
    d.status === "ready" &&
    !running &&
    !d.reviewed_at &&
    d.source !== "eval" &&
    user !== "sample-viewer";
  const finalized =
    !!d.reviewed_at &&
    d.source === "manual" &&
    !!d.operator &&
    !running &&
    user !== "sample-viewer";
  async function run(fn: () => Promise<unknown>) {
    if (busy) return;
    wait(true);
    report("");
    try {
      await fn();
    } catch (e) {
      report((e as Error).message);
    } finally {
      wait(false);
    }
  }
  function add(incoming: File[]) {
    void run(async () => {
      set(await addFiles(files, incoming));
      reset(crypto.randomUUID());
    });
  }
  function change(
    action: string,
    target?: string,
    reason?: string,
    request_id?: number,
  ) {
    void run(async () => {
      await api("/" + d.job + "/assignment", {
        ownership: d.ownership,
        revision,
        action,
        target,
        reason,
        request_id,
      });
      reload();
    });
  }
  const stamp = (value?: string) =>
    value ? new Date(value).toLocaleString("en-IN") : "";
  return (
    <section className="panel pad operations">
      <div role="status">
        <b>
          {running
            ? "Reassessing · " + (latest?.stage || last?.state)
            : last?.state === "failed"
              ? "Reassessment failed · previous result retained"
              : d.status === "processing"
                ? d.received_at
                  ? latest?.stage || "Awaiting extraction"
                  : "Document ingestion"
                : d.status === "ready"
                  ? "Assessment completed"
                  : d.processing_stage}
        </b>{" "}
        ·{" "}
        {d.review_state ||
          (d.reviewed_at
            ? "Reviewed"
            : d.assessment
              ? "Awaiting review"
              : "Received")}{" "}
        {d.assessment &&
          " · Latest successful v" +
            (last?.state === "ready" ? revision : (last?.previous ?? 0))}
        {d.roster && (
          <>
            {" "}
            ·{" "}
            {owner
              ? (d.roster[owner] || owner) + " since " + stamp(d.assigned_at)
              : "Unassigned"}
          </>
        )}
      </div>
      {d.inactive && (
        <p role="status">
          Officer unavailable or no recorded action for {d.inactive_hours}{" "}
          hours. A senior can reassign with a reason.
        </p>
      )}
      <details>
        <summary>
          Processing history {latest && " · Attempt " + latest.attempt}
        </summary>
        <ol aria-label="Processing events">
          {d.created_at && <li>Received · {stamp(d.created_at)}</li>}
          {d.received_at && (
            <li>Document ingestion complete · {stamp(d.received_at)}</li>
          )}
          {d.events?.map((e) => (
            <li key={[e.revision, e.attempt, e.stage].join("-")}>
              v{e.revision} · Attempt {e.attempt} · {e.stage} · {stamp(e.at)}
            </li>
          ))}
          {d.ready_at && (
            <li>Initial assessment completed · {stamp(d.ready_at)}</li>
          )}
          {last && (
            <li>
              Reassessment v{revision} · {last.state} ·{" "}
              {stamp(last.finished || last.started || last.requested)}
            </li>
          )}
        </ol>
      </details>
      <small>
        Received {stamp(d.created_at)}{" "}
        {d.processing_started &&
          " · Processing started " + stamp(d.processing_started)}{" "}
        {last && " · Reassessment " + stamp(last.started || last.requested)} ·
        Updated{" "}
        {stamp(
          [
            latest?.at,
            d.audit.at(-1)?.at,
            last?.finished,
            last?.started,
            last?.requested,
            d.ready_at,
            d.created_at,
          ]
            .filter(Boolean)
            .sort()
            .at(-1),
        )}
      </small>
      {last?.state === "failed" && (
        <p role="alert">
          {
            d.audit.find(
              (x) =>
                x.event === "refresh_failed" &&
                x.detail.revision === last.revision,
            )?.detail.failure
          }
          {last.receipt &&
            " Retry with fresh OCR to include the received documents."}
        </p>
      )}
      {last?.receipt && (
        <p>
          Receipt v{revision} · {last.receipt.names.join(", ")} · {last.state} ·{" "}
          {last.actor} · {stamp(last.requested)}
        </p>
      )}
      {(can || finalized) && (
        <div>
          {can && (
            <>
              {!owner && (
                <button disabled={busy} onClick={() => change("start")}>
                  Start review
                </button>
              )}
              {owner && !mine && (
                <span>Read only · Assigned to another officer</span>
              )}
              {mine && pending && d.senior && (
                <button disabled={busy} onClick={() => change("accept")}>
                  Accept senior review
                </button>
              )}
              {mine &&
                !pending &&
                d.review_state !== "awaiting evidence" &&
                last?.state !== "failed" && (
                  <button onClick={decision}>Record decision</button>
                )}
              {((mine && !pending) || d.senior) && (
                <details>
                  <summary>Manage review</summary>
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      const values = new FormData(e.currentTarget);
                      const op = String(values.get("action"));
                      if (confirm("Confirm " + op + "?"))
                        change(
                          op,
                          String(values.get("target")),
                          String(values.get("reason")),
                        );
                    }}
                  >
                    <select name="action" aria-label="Review action">
                      {mine && !pending && (
                        <>
                          <option value="request">Request evidence</option>
                          <option value="handover">Hand over</option>
                          <option value="escalate">Escalate to senior</option>
                          <option value="release">Release</option>
                        </>
                      )}
                      {d.senior && (
                        <option value="reassign">Senior reassignment</option>
                      )}
                    </select>
                    <select name="target" aria-label="Recipient">
                      <option value="">Choose recipient for transfer</option>
                      {Object.entries(d.roster ?? {})
                        .filter(([id]) => id !== owner)
                        .map(([id, name]) => (
                          <option key={id} value={id}>
                            {name}
                          </option>
                        ))}
                    </select>
                    <label>
                      Reason or document request
                      <input required name="reason" maxLength={500} />
                    </label>
                    <button disabled={busy}>Apply</button>
                  </form>
                </details>
              )}
            </>
          )}
          {(finalized || (mine && !pending && d.source === "manual")) && (
            <details>
              <summary>Add supporting documents</summary>
              <form
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => {
                  e.preventDefault();
                  add(Array.from(e.dataTransfer.files));
                }}
                onSubmit={(e) => {
                  e.preventDefault();
                  const values = new FormData(e.currentTarget);
                  if (
                    finalized &&
                    !confirm(
                      "Create a separate assessment? The recorded decision and submission stay unchanged.",
                    )
                  )
                    return;
                  void run(async () => {
                    await api("/reassess", {
                      scope: "evidence",
                      finalized,
                      token,
                      jobs: { [d.job]: revision },
                      ownership: { [d.job]: d.ownership },
                      reason: values.get("reason"),
                      addition: {
                        category,
                        ...(replacement
                          ? {
                              replaces: Number(values.get("replaces")),
                              confirmed: values.has("confirmed"),
                            }
                          : {}),
                        notes: values.get("notes"),
                        names: files.map((x) => x.file.name),
                        files: await Promise.all(
                          files.map((x) => encode(x.file)),
                        ),
                      },
                    });
                    set([]);
                    reload();
                  });
                }}
              >
                <label>
                  Drop or choose PDF, PNG or JPEG
                  <input
                    disabled={busy}
                    type="file"
                    multiple
                    accept="application/pdf,image/png,image/jpeg"
                    onChange={(e) => {
                      add(Array.from(e.target.files ?? []));
                      e.target.value = "";
                    }}
                  />
                </label>
                {files.map(({ file, digest }) => (
                  <Preview key={digest} file={file} />
                ))}
                <button
                  type="button"
                  disabled={busy}
                  className="ghost"
                  onClick={() => set([])}
                >
                  Clear selection
                </button>
                <label>
                  Category
                  <select
                    name="category"
                    value={category}
                    onChange={(e) => choose(e.target.value)}
                  >
                    {[
                      "supporting",
                      "supplementary invoice",
                      "replacement invoice",
                      "clarification",
                      "clinical",
                      "identity",
                    ].map((x) => (
                      <option key={x}>{x}</option>
                    ))}
                  </select>
                </label>
                {replacement && (
                  <fieldset>
                    <legend>Supersede one invoice</legend>
                    <label>
                      Original invoice
                      <select name="replaces" required defaultValue="">
                        <option value="">Select original file</option>
                        {invoices.map((n) => (
                          <option key={n} value={n}>
                            File {n + 1} ·{" "}
                            {pages
                              .filter((p) => p.ordinal === n)
                              .flatMap(
                                (p) => p.invoices?.map((i) => i.number) ?? [],
                              )
                              .join(", ")}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label>
                      <input name="confirmed" type="checkbox" required /> I
                      checked both originals. The selected invoice will be
                      excluded from this assessment and retained in history.
                    </label>
                    {files.length !== 1 && (
                      <p>Select exactly one replacement file.</p>
                    )}
                  </fieldset>
                )}
                <label>
                  Reason
                  <input name="reason" required maxLength={500} />
                </label>
                <label>
                  Notes
                  <input name="notes" maxLength={500} />
                </label>
                <button
                  disabled={
                    busy || !files.length || (replacement && files.length !== 1)
                  }
                >
                  Receive and reassess
                </button>
              </form>
            </details>
          )}
        </div>
      )}
      {requests.map((a) => (
        <article key={a.id}>
          Outstanding request · {a.actor} · {a.detail.reason}
          {can && mine && !pending && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                change(
                  "resolve",
                  undefined,
                  String(new FormData(e.currentTarget).get("reason")),
                  a.id,
                );
              }}
            >
              <label>
                Verification and source
                <input required name="reason" maxLength={500} />
              </label>
              <button disabled={busy}>Resolve this request</button>
            </form>
          )}
        </article>
      ))}
      {d.audit
        .filter((a) => a.event === "escalate")
        .slice(-1)
        .map((a) => (
          <p key={a.at}>
            Latest {a.event} · {a.actor} · {a.detail.reason}
          </p>
        ))}
      {busy && <span role="status">Working…</span>}
      {message && (
        <p role="alert">
          {message} <button onClick={reload}>Refresh claim</button>
        </p>
      )}
    </section>
  );
}
