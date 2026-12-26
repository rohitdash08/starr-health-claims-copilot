import { failureMessage } from "./activity";
import { ActionDialog } from "../../components/ActionDialog";
import { ManageReview } from "./ManageReview";
import { Lifecycle } from "./ClaimLifecycle";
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
  settlement,
  d,
  user,
  api,
  reload,
  decision,
  done,
}: {
  settlement?: string;
  d: Detail;
  user: string;
  api: Api;
  reload: () => void;
  decision: () => void;
  done: (message: string) => void;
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
      done(
        action === "start"
          ? "Review started."
          : action === "accept"
            ? "Senior review accepted."
            : "Request resolved.",
      );
    });
  }
  const [confirmEvidence, ask] = useState<() => Promise<void>>();
  return (
    <section className="panel operations" tabIndex={-1}>
      <Lifecycle settlement={settlement} d={d} />
      {confirmEvidence && (
        <ActionDialog
          title="Create separate assessment"
          action="Create assessment"
          close={() => ask(undefined)}
          submit={confirmEvidence}
          conflict={reload}
        >
          Reassess claim {d.claim_id} with the new evidence? The recorded
          decision and submission stay unchanged.
        </ActionDialog>
      )}
      {last?.state === "failed" && (
        <p role="alert">
          {failureMessage(
            d.audit.find(
              (x) =>
                x.event === "refresh_failed" &&
                x.detail.revision === last.revision,
            )?.detail.failure,
          )}{" "}
          Previous assessment retained.
        </p>
      )}
      {last?.receipt && (
        <p>
          Receipt v{revision} · {last.receipt.names.join(", ")} · {last.state} ·{" "}
          {last.actor} · {new Date(last.requested).toLocaleString("en-IN")}
        </p>
      )}
      {(can || finalized) && (
        <div className="operation-actions">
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
                <ManageReview
                  d={d}
                  api={api}
                  owned={mine && !pending}
                  refresh={reload}
                  done={done}
                  busy={busy}
                />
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
                  const upload = async () => {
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
                    done("Supporting documents received. Reassessment queued.");
                  };
                  if (finalized) ask(() => upload);
                  else void run(upload);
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
