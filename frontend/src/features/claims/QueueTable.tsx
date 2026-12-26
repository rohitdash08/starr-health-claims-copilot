import { type ReactNode, type Ref } from "react";
import { Settings2 } from "lucide-react";
import { duration, stages } from "./queue";
import { maySelect, readable, stage, type Row } from "./domain";
import { Amount, Recommendation, Status } from "../../components/ui";

export default function QueueTable({
  hidden,
  set,
  rows,
  viewer,
  operator,
  selection,
  toggle,
  open,
  scrollRef,
}: {
  hidden: string[];
  set: (value: string[]) => void;
  rows: Row[];
  viewer: boolean;
  operator: boolean;
  selection: Record<string, number>;
  toggle: (row: Row, checked: boolean) => void;
  open: (id: string) => void;
  scrollRef: Ref<HTMLDivElement>;
}) {
  const columns: Record<string, (r: Row) => ReactNode> = {
    Patient: (r) => r.patient,
    Hospital: (r) => r.hospital,
    ...(!viewer ? { Policy: (r: Row) => r.policy_number } : {}),
    Source: (r) => readable(r.source),
    Status: (r) => <Status code={stages.indexOf(stage(r))}>{stage(r)}</Status>,
    Billed: (r) => <Amount value={r.billed} />,
    Recommended: (r) =>
      r.reasons?.includes("policy_unavailable") ? (
        "Unverified"
      ) : (
        <Amount value={r.payable} />
      ),
    Recommendation: (r) => (
      <>
        <Recommendation value={r.decision} />
        {r.eligible_in_full && <small>Eligible in full · §5.1</small>}
      </>
    ),
    Checks: (r) => {
      const issues = [...new Set([...(r.flags ?? []), ...(r.reasons ?? [])])];
      return issues.length ? (
        <span className="queue-reason" title={issues.map(readable).join(", ")}>
          {readable(issues[0])}
          {issues.length > 1 ? " +" + (issues.length - 1) : ""}
        </span>
      ) : null;
    },
    ...(!viewer
      ? {
          "Officer decision": (r: Row) =>
            r.officer_decision ? readable(r.officer_decision) : null,
        }
      : {}),
    "Received · IST": (r) =>
      new Date(r.created_at).toLocaleString("en-IN", {
        timeZone: "Asia/Kolkata",
        day: "numeric",
        month: "short",
        hour: "2-digit",
        minute: "2-digit",
      }),
    Elapsed: (r) => duration(Number(r.seconds)),
  };
  const visible = Object.keys(columns).filter((k) => !hidden.includes(k));
  return (
    <>
      <details className="columns">
        <summary>
          <Settings2 /> Columns
        </summary>
        <div>
          {Object.keys(columns).map((k) => (
            <label key={k}>
              <input
                type="checkbox"
                checked={!hidden.includes(k)}
                onChange={() =>
                  set(
                    hidden.includes(k)
                      ? hidden.filter((x) => x !== k)
                      : [...hidden, k],
                  )
                }
              />
              {k}
            </label>
          ))}
        </div>
      </details>
      <div
        ref={scrollRef}
        className="scroll grid-scroll"
        tabIndex={0}
        role="region"
        aria-label="Claim activity"
      >
        <table className="queue">
          <thead>
            <tr>
              <th>Claim ID</th>
              {visible.map((k) => (
                <th
                  key={k}
                  className={
                    ["Billed", "Recommended"].includes(k) ? "numeric" : ""
                  }
                >
                  {k}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.job} onClick={() => open(r.job)}>
                <td>
                  {operator && maySelect(r, viewer, operator) && (
                    <input
                      type="checkbox"
                      aria-label={"Select " + r.claim_id}
                      checked={r.job in selection}
                      onClick={(e) => e.stopPropagation()}
                      onChange={(e) => toggle(r, e.target.checked)}
                    />
                  )}
                  <button
                    className="link"
                    aria-label={"Open claim " + r.claim_id}
                  >
                    {r.claim_id}
                    {!viewer && (
                      <small style={{ display: "block" }}>
                        {r.assigned_to ||
                          (r.source === "eval"
                            ? "Evaluation"
                            : "Unassigned")}{" "}
                        ·{" "}
                        {["queued", "processing"].includes(
                          r.refresh_state || "",
                        )
                          ? r.refresh_state === "queued"
                            ? "Reassessment queued"
                            : "Reassessing · " + (r.live_stage || "Starting")
                          : r.refresh_state === "failed"
                            ? "Refresh failed"
                            : r.status === "processing"
                              ? r.received_at
                                ? r.live_stage || "Awaiting extraction"
                                : "Document ingestion"
                              : r.review_state ||
                                (r.reviewed_at
                                  ? "Reviewed"
                                  : r.status === "ready"
                                    ? "Awaiting review"
                                    : r.status)}
                      </small>
                    )}
                  </button>
                </td>
                {visible.map((k) => (
                  <td
                    key={k}
                    className={
                      ["Billed", "Recommended"].includes(k) ? "numeric" : ""
                    }
                  >
                    {columns[k](r) ?? "—"}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
