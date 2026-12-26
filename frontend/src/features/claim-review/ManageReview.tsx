import { useState } from "react";
import { ActionDialog } from "../../components/ActionDialog";
import type { Detail } from "../claims/domain";
import type { Api } from "../../services/api";

const actions = {
  reassign: [
    "Reassign claim",
    "Confirm reassignment",
    "Reassignment reason",
    "Review access transfers to the new officer. The previous owner can no longer edit this claim.",
  ],
  handover: [
    "Hand over claim",
    "Confirm handover",
    "Handover notes",
    "The receiving officer takes responsibility for this review and its outstanding requests.",
  ],
  escalate: [
    "Escalate to senior",
    "Confirm escalation",
    "Reason for escalation",
    "The senior officer must accept the escalation before continuing the review.",
  ],
  request: [
    "Request evidence",
    "Record request",
    "Required documents and reason",
    "This records an internal request and blocks the decision until verification. No message will be sent.",
  ],
  release: [
    "Release claim",
    "Confirm release",
    "Release reason",
    "The claim returns to the unassigned queue. You will lose editing access.",
  ],
} as const;
type Op = keyof typeof actions;
export function ManageReview({
  d,
  api,
  owned,
  done,
  refresh,
  busy,
}: {
  d: Detail;
  api: Api;
  owned: boolean;
  done: (message: string) => void;
  refresh: () => void;
  busy: boolean;
}) {
  const options = (Object.keys(actions) as Op[]).filter((op) =>
    op === "reassign" ? d.senior : owned,
  );
  const [op, select] = useState<Op>(owned ? "request" : "reassign"),
    [draft, set] = useState<{ target?: string; reason: string }>();
  const [title, label, field, description] = actions[op];
  const transfer = ["reassign", "escalate", "handover"].includes(op);
  const name = (id?: string) => (id ? (d.roster?.[id] ?? id) : "Unassigned");
  return (
    <details className="manage-review">
      <summary>Manage review</summary>
      <form
        key={op}
        onSubmit={(e) => {
          e.preventDefault();
          const data = new FormData(e.currentTarget);
          const reason = String(data.get("reason")).trim();
          if (!reason) return;
          set({
            target: transfer ? String(data.get("target")) : undefined,
            reason,
          });
        }}
      >
        <label>
          Review action
          <select value={op} onChange={(e) => select(e.target.value as Op)}>
            {options.map((key) => (
              <option key={key} value={key}>
                {actions[key][0]}
              </option>
            ))}
          </select>
        </label>
        {transfer && (
          <label>
            {op === "escalate" ? "Senior officer" : "New assigned officer"}
            <select name="target" required defaultValue="">
              <option value="">Choose officer</option>
              {Object.entries(d.roster ?? {})
                .filter(([id]) => id !== d.assigned_to)
                .map(([id, text]) => (
                  <option value={id} key={id}>
                    {text}
                  </option>
                ))}
            </select>
          </label>
        )}
        <label className="review-reason">
          {field}
          <textarea
            required
            rows={2}
            maxLength={500}
            name="reason"
            onChange={(e) =>
              e.target.setCustomValidity(
                e.target.value.trim() ? "" : "Enter a reason.",
              )
            }
          />
        </label>
        <button disabled={busy}>{title}</button>
      </form>
      {draft && (
        <ActionDialog
          title={title}
          action={label}
          close={() => set(undefined)}
          conflict={refresh}
          submit={async () => {
            await api("/" + d.job + "/assignment", {
              action: op,
              ...draft,
              ownership: d.ownership,
              revision: d.history?.[0]?.revision ?? 0,
            });
            done(
              draft.target
                ? "Claim assigned to " + name(draft.target) + "."
                : op === "request"
                  ? "Evidence request recorded."
                  : "Claim released.",
            );
          }}
        >
          <strong>
            {d.assessment?.result.fields.patient_name ||
              "Patient name unavailable"}
          </strong>
          <p>Claim ID · {d.claim_id}</p>
          <dl>
            <dt>Current assigned officer</dt>
            <dd>{name(d.assigned_to)}</dd>
            {transfer && (
              <>
                <dt>New assigned officer</dt>
                <dd>{name(draft.target)}</dd>
              </>
            )}
            <dt>{field}</dt>
            <dd>{draft.reason}</dd>
          </dl>
          <p>{description}</p>
        </ActionDialog>
      )}
    </details>
  );
}
