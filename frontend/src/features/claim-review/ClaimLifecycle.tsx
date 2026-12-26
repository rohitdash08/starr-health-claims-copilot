import {
  Check,
  Clock3,
  Minus,
  AlertCircle,
  RefreshCw,
  CircleDot,
} from "lucide-react";
import { lifecycle } from "./lifecycle";
import type { Detail } from "../claims/domain";
const icons = {
  attention: AlertCircle,
  completed: Check,
  active: CircleDot,
  failed: AlertCircle,
  reassessing: RefreshCw,
  pending: Clock3,
  unavailable: Minus,
};
export function Lifecycle({
  d,
  settlement,
}: {
  d: Detail;
  settlement?: string;
}) {
  const { status, stages, latest } = lifecycle(d, settlement),
    last = d.history?.[0],
    revision = last?.revision ?? 0,
    owner = d.assigned_to;
  const stamp = (s?: string) => (s ? new Date(s).toLocaleString("en-IN") : "");
  return (
    <div className="lifecycle">
      <div className="phase-info">
        <strong role="status">{status}</strong>
        {d.assessment && (
          <span>
            Successful v
            {d.successful_revision ??
              (last?.state === "ready" ? revision : (last?.previous ?? 0))}
          </span>
        )}
        {d.roster && (
          <span>
            {owner
              ? (d.roster[owner] ?? owner) +
                (d.assigned_at ? " · " + stamp(d.assigned_at) : "")
              : "Unassigned"}
          </span>
        )}
      </div>
      <ol aria-label="Claim lifecycle">
        {stages.map(([title, state]) => {
          const Icon = icons[state];
          return (
            <li data-state={state} key={title}>
              <Icon aria-hidden="true" size={16} />
              <span>
                {title}
                <small>{state}</small>
              </span>
            </li>
          );
        })}
      </ol>
      {d.inactive && (
        <p role="status">
          No recent officer activity or account unavailable. A senior can
          reassign this claim.
        </p>
      )}
      <details>
        <summary>
          Processing history {latest && " · Attempt " + latest.attempt}
        </summary>
        <ol aria-label="Processing events">
          {settlement && (
            <li>
              Last known settlement status · {settlement.replaceAll("_", " ")}
            </li>
          )}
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
      </details>
    </div>
  );
}
